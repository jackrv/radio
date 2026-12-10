"""Оновлення коду Pi з Mac (./r345 update pi, кнопка «Оновити код Pi»): Pi сама бере main із GitHub.

По SSH запускається `python -m server.pi_updates update` — те саме, що кнопка «Оновити» в панелі Pi:
лише вперед, залежності, перевірка імпорту, відкат, перезапуск служб. Тому коміт Mac має вже бути на GitHub.
До 10.12 Mac слав файли сам; це лишало на Pi застарілі копії й тепер зіпсувало б її git-копію.
"""
import json
import re
import subprocess
import threading
import time
from pathlib import Path

from shared.busy import Busy, exclusive

FOLDER = "radio345-hub"
COMMAND = f"cd {FOLDER} && .venv/bin/python -m server.pi_updates update"


class UpdateError(Exception):
    """Текст показується оператору."""


class PiUpdate:
    def __init__(self, root, host, run=subprocess.run):
        self.root, self.host, self.run = Path(root), host, run
        self.state, self.thread, self.guard = {"phase": "idle"}, None, threading.Lock()

    def read(self):
        return {**self.state, "active": self.thread is not None and self.thread.is_alive()}

    def git(self, *args, timeout=20):
        try:
            done = self.run(["git", "-C", str(self.root), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    def source(self):
        """Коміт Mac має бути на GitHub (у main або раніше): Pi бере саме звідти."""
        commit = self.git("rev-parse", "HEAD") or ""
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise UpdateError("Не вдалося визначити коміт")
        if self.git("status", "--porcelain", "--untracked-files=no") != "":
            raise UpdateError("На Mac є незакомічені зміни: на Pi потрапить лише закомічене й запушене — спершу commit і push")
        out = self.git("ls-remote", "origin", "refs/heads/main", timeout=15)
        if not out:
            raise UpdateError("GitHub недоступний: перевірте інтернет")
        remote = out.split()[0]
        if commit != remote and self.git("merge-base", "--is-ancestor", commit, remote) is None:
            raise UpdateError("Коміт Mac ще не на GitHub: спершу git push")
        return remote

    def start(self):
        with self.guard:
            if not self.host:
                raise UpdateError("Не налаштовано RADIO345_PI_SSH")
            if self.read()["active"]:
                raise UpdateError("Оновлення вже триває")
            self.source()
            self.state = {"phase": "updating"}
            self.thread = threading.Thread(target=self.update, name="pi-update", daemon=True)
            self.thread.start()

    def update(self):
        try:
            with exclusive(self.root):
                self.state = self._update()
        except Busy as exc:
            self.state = {"phase": "failed", "error": str(exc)}
        except Exception as exc:
            text = str(exc) if isinstance(exc, UpdateError) else f"Несподівана помилка: {type(exc).__name__}"
            self.state = {"phase": "failed", "error": text}

    def _update(self):
        try:
            done = self.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--", self.host, COMMAND],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1500)
        except (OSError, subprocess.TimeoutExpired):
            raise UpdateError("Pi не відповіла вчасно") from None
        try:
            result = json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            if done.returncode == 255:
                raise UpdateError("SSH до Pi недоступний") from None
            raise UpdateError("Pi не вміє оновлюватися з GitHub: один раз на Pi sh deploy/hub/git-setup.sh "
                              "(стара версія — кнопка «Оновити» в панелі Pi)") from None
        if result.get("phase") != "done":
            raise UpdateError(result.get("error") or "Pi не виконала оновлення")
        return {"phase": "done", "changed": bool(result.get("changed")), "units": result.get("units") or [],
                "restart_failed": result.get("restart_failed") or [], "at": time.time()}
