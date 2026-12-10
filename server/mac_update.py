"""Оновлення коду цього Mac із GitHub: лише вперед (ff-only) і лише з чистого дерева. Збій перевірки повертає попередній коміт."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from shared.busy import Busy, exclusive

CHECK_S = 600.0
MODULES = "server.radio_node,server.asr_service,server.api.local_dashboard,server.api.local_server,worker.asr_worker,radio345,shared.radio_stream"
SUPERVISOR = ("radio345.py", "shared/r345_control.py", "shared/process_guard.py", "shared/conflict.py")
WORKER_MANIFEST = "deploy/profiles/mac-worker.files"


class UpdateError(Exception):
    """Текст показується оператору."""


class MacUpdate:
    NAME = "Mac"                       # у текстах помилок
    MANIFEST = WORKER_MANIFEST         # профіль із частиною файлів (sparse checkout)
    def __init__(self, root, run=subprocess.run, control=None, clock=time.monotonic, source="origin", python=None):
        """``source`` — звідки брати main: GitHub (origin) чи інша папка (служба Whisper бере коміт розробки,
        як Pi); ``python`` — інтерпретатор цієї папки для перевірки імпорту й залежностей."""
        self.root, self.run, self.control, self.clock = Path(root), run, control, clock
        self.source, self.python = source, python or sys.executable
        self.state, self.thread, self.guard = {"phase": "idle"}, None, threading.Lock()
        self._checked, self._available = float("-inf"), None

    def git(self, *args, timeout=60, input_text=None):
        stdin = {"stdin": subprocess.DEVNULL} if input_text is None else {"input": input_text}
        try:
            done = self.run(["git", "-C", str(self.root), *args], **stdin, capture_output=True, text=True, timeout=timeout,
                            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    def available(self):
        """Новий коміт main на GitHub, якого тут немає, або None. Мережа — не частіше разу на 10 хв."""
        if self.clock() - self._checked >= CHECK_S:
            self._checked = self.clock()
            out = self.git("ls-remote", "origin", "refs/heads/main", timeout=10)
            remote = out.split()[0] if out else None
            # Є в нашій історії — ми не позаду (могли бути попереду).
            known = remote is None or self.git("merge-base", "--is-ancestor", remote, "HEAD") is not None
            self._available = None if known else remote
        return self._available

    def read(self):
        # Спершу «чи триває», потім стан: available() ходить у мережу до 10 с, і швидке оновлення
        # (служба з сусідньої папки) встигало завершитися — повертався застарілий «copying» з active=False.
        active = self.thread is not None and self.thread.is_alive()
        available = self.available()
        return {**self.state, "available": available, "active": active}

    def precheck(self):
        if self.git("rev-parse", "--abbrev-ref", "HEAD") != "main":
            raise UpdateError(f"{self.NAME} не на гілці main")
        if self.git("status", "--porcelain", "--untracked-files=no") != "":
            raise UpdateError(f"На {self.NAME} є незакомічені зміни: спершу commit")

    def start(self):
        with self.guard:
            if self.thread is not None and self.thread.is_alive():
                raise UpdateError("Оновлення вже триває")
            self.precheck()
            self.state = {"phase": "copying"}
            self.thread = threading.Thread(target=self.update, name="mac-update", daemon=True)
            self.thread.start()

    def update(self):
        try:
            with exclusive(self.root):
                self._update()
        except Busy as exc:
            self.state = {"phase": "failed", "error": str(exc)}
        except UpdateError as exc:
            self.state = {"phase": "failed", "error": str(exc)}
        except Exception as exc:
            self.state = {"phase": "failed", "error": f"Несподівана помилка: {type(exc).__name__}"}
        self._checked = float("-inf")

    def _update(self):
        before = self.git("rev-parse", "HEAD")
        if self.git("fetch", "-q", self.source, "main", timeout=120) is None:
            raise UpdateError("GitHub недоступний: перевірте інтернет" if self.source == "origin" else "Папка розробки недоступна")
        target = self.git("rev-parse", "FETCH_HEAD")
        if self.git("merge-base", "--is-ancestor", target, "HEAD") is not None:
            self.refresh_worker_checkout()
            self.state = {"phase": "done", "changed": False}
            return
        if self.git("merge-base", "--is-ancestor", "HEAD", target) is None:
            raise UpdateError(f"{self.NAME} і GitHub розійшлися: об'єднайте вручну")
        changed = (self.git("diff", "--name-only", before, target) or "").splitlines()
        if self.git("merge", "-q", "--ff-only", target) is None:
            raise UpdateError("Не вдалося застосувати оновлення")
        self.state = {"phase": "checking"}
        try:
            self.refresh_worker_checkout()
            if any(n.startswith("deploy/requirements/") for n in changed):
                self._python("-m", "pip", "install", "-q", "-r", self.requirements(), error="Залежності не встановилися")
            self._python("-c", "import " + ",".join(self.modules()), error="Новий код не завантажується")
        except UpdateError as exc:
            if self.git("reset", "-q", "--keep", before) is None:
                raise UpdateError(f"{exc}; повернути попередній код не вдалося") from None
            try:
                self.refresh_worker_checkout()
            except UpdateError:
                raise UpdateError(f"{exc}; попередній коміт повернуто, список файлів не відновлено") from None
            raise UpdateError(f"{exc}; повернуто попередній") from None
        self.state = {"phase": "restarting"}
        self.state = {"phase": "done", "changed": True, **self.restart(changed), "at": time.time()}

    def restart(self, changed):
        """Перезапуск служб після оновлення; повертає додаткові поля стану."""
        if self.control is not None:
            running = self.control.read()
            if running:
                self.control.request("restart", [n for n, p in running["processes"].items() if p.get("wanted", True)])
        return {"supervisor": any(n in SUPERVISOR for n in changed)}

    def refresh_worker_checkout(self):
        manifest = self.root / self.MANIFEST
        if not manifest.is_file() or self.git("config", "--bool", "--get", "core.sparseCheckout") != "true":
            return
        try:
            paths = manifest.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise UpdateError("Не вдалося прочитати список файлів профілю") from exc
        if self.git("sparse-checkout", "set", "--no-cone", "--stdin", input_text=paths) is None:
            raise UpdateError("Не вдалося застосувати список файлів профілю")

    def modules(self):
        """Лише модулі, що є в цій папці: служба Whisper (профіль mac-worker) має частину файлів."""
        present = [m for m in MODULES.split(",") if (self.root / (m.replace(".", "/") + ".py")).is_file()]
        return present or MODULES.split(",")

    def requirements(self):
        """Залежності профілю папки (RADIO345_PROFILE у .env); типово — повні для розробки."""
        try:
            from dotenv import dotenv_values
            import tomllib
            name = (dotenv_values(self.root / ".env").get("RADIO345_PROFILE") or "").strip()
            with open(self.root / "deploy" / "profiles" / f"{name}.toml", "rb") as f:
                wanted = tomllib.load(f).get("requirements")
            if wanted and (self.root / wanted).is_file():
                return wanted
        except (OSError, ValueError, ImportError):
            pass
        return "deploy/requirements/dev.txt"

    def _python(self, *args, error):
        try:
            done = self.run([self.python, *args], cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=900)
        except (OSError, subprocess.TimeoutExpired):
            raise UpdateError(error) from None
        if done.returncode:
            raise UpdateError(error)
