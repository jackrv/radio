"""Оновлення коду Pi з панелі Mac або ./r345 update: Mac шле по SSH свій коміт (push не потрібен); лише файли профілю pi.
Збій перевірки повертає попередній код.

База, .env, архів і юніти systemd не зачіпаються (юніти — sudo sh deploy/hub/install.sh --units, якщо змінилися).
"""
import gzip
import hashlib
import json
import re
import shlex
import subprocess
import threading
import time
from pathlib import Path

from server import devices
from shared.busy import Busy, exclusive
from shared.paths import REMOTE_PLACE

FOLDER = "radio345-hub"

# Виконується на Pi стандартним python3. prepare: копія чинного коду; unpack: присланий коміт; finish: зайве, залежності, імпорт, юніти.
REMOTE = REMOTE_PLACE + r'''
import hashlib, json, os, shutil, subprocess, sys, tarfile
root = os.path.join(os.path.expanduser("~"), sys.argv[1])
os.chdir(root)
os.makedirs(".local-data", 0o700, exist_ok=True)
backup = os.path.join(place(".", ".local-backups"), "code-before-update.tar.gz")
def names(path):
    try:
        with open(path) as f:
            return [l.strip().lstrip("/") for l in f if l.strip() and not l.startswith("#")]
    except OSError:
        return []
def safe(name):
    return not os.path.isabs(name) and ".." not in name.split("/") and not name.split("/")[0].startswith(".local") and name != ".env"
def digest(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None
def requirements_digest(path, seen=None):
    # Разом із файлами з «-r»: зміна pi.txt (підключений із hub.txt) теж має ставити залежності.
    seen = set() if seen is None else seen
    if path in seen:
        return ""
    seen.add(path)
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    parts = [hashlib.sha256(data).hexdigest()]
    for line in data.decode("utf-8", "replace").splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith(("-r ", "--requirement ")):
            parts.append(str(requirements_digest(os.path.join(os.path.dirname(path), line.split(None, 1)[1].strip()), seen)))
    return hashlib.sha256("|".join(parts).encode()).hexdigest()
def restore():
    with open(backup + ".json") as f:
        old = json.load(f)
    for name in names("deploy/profiles/pi.files"):
        if safe(name) and name not in old["names"] and os.path.isfile(name):
            os.unlink(name)
    with tarfile.open(backup) as tar:
        tar.extractall(".", filter="data") if hasattr(tarfile, "data_filter") else tar.extractall(".")
step = sys.argv[2]
if step == "prepare" and os.path.isdir(".git"):
    sys.exit("github")   # Pi оновлюється з GitHub у своїй панелі; надіслані файли зіпсували б git-копію
if step == "prepare":
    os.makedirs(os.path.dirname(backup), 0o700, exist_ok=True)
    have = [n for n in names("deploy/profiles/pi.files") if safe(n) and os.path.isfile(n)]
    with tarfile.open(backup + ".tmp", "w:gz") as tar:
        for n in have:
            tar.add(n)
    os.chmod(backup + ".tmp", 0o600)
    os.replace(backup + ".tmp", backup)
    with open(backup + ".json", "w") as f:
        json.dump({"names": have, "requirements": requirements_digest("deploy/requirements/hub.txt")}, f)
    print(json.dumps({"ok": True}))
elif step == "unpack":
    sent = os.path.join(".local-data", "code-update.tar.gz")
    try:
        if digest(sent) != sys.argv[3]:
            sys.exit("checksum")
        with tarfile.open(sent, "r:gz") as tar:
            members = [m for m in tar.getmembers() if m.isfile() or m.isdir()]
            manifest = [m for m in members if m.isfile() and m.name == "deploy/profiles/pi.files"]
            if not manifest:
                sys.exit("manifest")
            lines = tar.extractfile(manifest[0]).read().decode().splitlines()
            wanted = [l.strip().lstrip("/") for l in lines if l.strip() and not l.startswith("#")]
            if not all(safe(n) for n in wanted) or not all(safe(m.name) for m in members) or {m.name for m in members if m.isfile()} != set(wanted):
                sys.exit("manifest")
            try:
                tar.extractall(".", members=members, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
            except Exception:
                restore(); sys.exit("extract")
    except (OSError, EOFError, tarfile.TarError):
        sys.exit("checksum")
    finally:
        if os.path.exists(sent):
            os.unlink(sent)
    shutil.rmtree(place(".", ".local-code.git"), ignore_errors=True)   # кеш колишнього завантаження з GitHub
    print(json.dumps({"ok": True}))
elif step == "restore":
    restore()
    print(json.dumps({"ok": True}))
else:
    with open(backup + ".json") as f:
        old = json.load(f)
    new = set(names("deploy/profiles/pi.files"))
    if not new:
        sys.exit("manifest")
    if requirements_digest("deploy/requirements/hub.txt") != old["requirements"]:
        if subprocess.run([".venv/bin/pip", "install", "-q", "-r", "deploy/requirements/hub.txt"], stdin=subprocess.DEVNULL, capture_output=True).returncode:
            restore(); sys.exit("pip")
    modules = "server.radio_node,server.asr_service,server.api.local_dashboard,server.api.local_server,server.miniapp_tunnel"
    check = subprocess.run([".venv/bin/python", "-c", "import " + modules], capture_output=True, stdin=subprocess.DEVNULL)
    if check.returncode:
        restore(); sys.exit("import")
    for name in old["names"]:
        if name not in new and safe(name) and os.path.isfile(name):
            os.unlink(name)
    with open(place(".", ".local-commit"), "w") as f:
        f.write(sys.argv[3])
    user, units = os.environ.get("USER", ""), []
    for unit in ("node", "asr", "panel", "api", "tunnel"):
        installed = "/etc/systemd/system/radio345-%s.service" % unit
        if os.path.exists(installed):
            with open("deploy/hub/radio345-%s.service" % unit) as f:
                want = f.read().replace("@USER@", user).replace("@ROOT@", root)
            with open(installed) as f:
                if f.read() != want:
                    units.append(unit)
    print(json.dumps({"ok": True, "units": units}))
'''
ERRORS = {"github": "Pi оновлюється з GitHub: кнопка «Оновити» в картці «Оновлення» панелі Pi",
          "pip": "Залежності не встановилися; повернуто попередній код", "import": "Новий код на Pi не завантажується; повернуто попередній",
          "manifest": "Пошкоджений список файлів у коміті", "checksum": "Код пошкоджено під час передавання; нічого не змінено",
          "extract": "Код не розпакувався; повернуто попередній"}


class UpdateError(Exception):
    """Текст показується оператору."""


class PiUpdate:
    def __init__(self, root, host, run=subprocess.run, control=devices.control_pi, fetch=devices.remote, sleep=time.sleep):
        self.root, self.host, self.run, self.control, self.fetch, self.sleep = Path(root), host, run, control, fetch, sleep
        self.state, self.thread, self.guard = {"phase": "idle"}, None, threading.Lock()
        self.unpushed = 0

    def read(self):
        return {**self.state, "active": self.thread is not None and self.thread.is_alive()}

    def source(self):
        """Коміт Mac; змінене — відмова: інакше невідомо, який код на Pi. Скільки комітів ще не на GitHub — у read()."""
        def git(*args):
            done = self.run(["git", "-C", str(self.root), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
            return done.stdout.strip() if done.returncode == 0 else None
        commit = git("rev-parse", "HEAD") or ""
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise UpdateError("Не вдалося визначити коміт")
        if git("status", "--porcelain", "--untracked-files=normal") != "":
            raise UpdateError("На Mac є незакомічені зміни: спершу commit")
        ahead = git("rev-list", "--count", f"origin/main..{commit}") or ""
        self.unpushed = int(ahead) if ahead.isdigit() else 0
        return commit

    def archive(self, commit):
        """Файли профілю pi з коміту — те, що поїде на Pi."""
        def git(*args):
            done = self.run(["git", "-C", str(self.root), *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            if done.returncode:
                raise UpdateError(ERRORS["manifest"])
            return done.stdout
        listing = git("show", f"{commit}:deploy/profiles/pi.files").decode().splitlines()
        names = [n.strip().lstrip("/") for n in listing if n.strip() and not n.startswith("#")]
        if not names:
            raise UpdateError(ERRORS["manifest"])
        return gzip.compress(git("archive", "--format=tar", commit, "--", *names), mtime=0)

    def _send(self, data):
        try:
            done = self.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--", self.host,
                             f"umask 077; cat > {FOLDER}/.local-data/code-update.tar.gz"], input=data, capture_output=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired):
            raise UpdateError("Pi не відповіла вчасно") from None
        if done.returncode:
            raise UpdateError("SSH до Pi недоступний" if done.returncode == 255 else "Код не передано на Pi; нічого не змінено")

    def start(self):
        with self.guard:
            if not self.host:
                raise UpdateError("Не налаштовано RADIO345_PI_SSH")
            if self.read()["active"]:
                raise UpdateError("Оновлення вже триває")
            commit = self.source()
            self.state = {"phase": "sending"}
            self.thread = threading.Thread(target=self.update, args=(commit,), name="pi-update", daemon=True)
            self.thread.start()

    def _remote(self, step, *args, timeout=900):
        try:
            done = self.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--", self.host,
                             " ".join(["python3 -I -", FOLDER, step, *map(shlex.quote, args)])], input=REMOTE, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            raise UpdateError("Pi не відповіла вчасно") from None
        if done.returncode:
            last = (done.stderr or "").strip().splitlines()[-1:]
            raise UpdateError(ERRORS.get(last[0] if last else "", "SSH до Pi недоступний" if done.returncode == 255 else "Pi не виконала оновлення"))
        try:
            return json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise UpdateError("Незрозуміла відповідь Pi") from None

    def update(self, commit):
        try:
            with exclusive(self.root):
                self._update(commit)
        except Busy as exc:
            self.state = {"phase": "failed", "error": str(exc)}

    def _update(self, commit):
        try:
            data = self.archive(commit)
            self._remote("prepare", timeout=120)
            self._send(data)
            self._remote("unpack", hashlib.sha256(data).hexdigest())
            self.state = {"phase": "checking"}
            result = self._remote("finish", commit)
            self.state = {"phase": "restarting"}
            alive = [n for n, p in (self.fetch(self.host).get("processes") or {}).items() if p.get("alive")]
            for process in alive:
                self.control(self.host, process, "restart")
            self.sleep(8)
            state = self.fetch(self.host).get("processes") or {}
            down = [n for n in alive if not state.get(n, {}).get("alive")]
            if down:
                raise UpdateError("Код оновлено, але не піднялися: " + ", ".join(down))
            self.state = {"phase": "done", "units": result.get("units") or [], "unpushed": self.unpushed, "at": time.time()}
        except Exception as exc:
            text = str(exc) if isinstance(exc, (UpdateError, devices.Refused)) else f"Несподівана помилка: {type(exc).__name__}"
            self.state = {"phase": "failed", "error": text}
