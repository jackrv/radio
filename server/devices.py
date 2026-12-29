"""Стан пристрою, на якому працює панель: служби (systemd або r345), база, звук. Без секретів і текстів ефіру."""
import hashlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from shared.paths import REMOTE_PLACE, place

ROOT = Path(__file__).resolve().parent.parent
UNITS = ("node", "asr", "bot", "panel", "api", "tunnel")
FRESH_S = 10.0
WATCH_S = 1.0    # панель стежить за командою до кінця
STATE_TIMEOUT_S = 12

# Стан служб systemd: виконується python3 -I зі stdin; виводить один рядок JSON.
REMOTE = REMOTE_PLACE + r'''
import hashlib, json, os, shutil, sqlite3, subprocess, sys, time
root = os.path.expanduser("~/" + sys.argv[1])
out = {"processes": {}}
for name in sys.argv[2].split(","):
    unit = "radio345-" + name
    r = subprocess.run(["systemctl", "show", unit, "-p", "ActiveState,UnitFileState,NRestarts,ExecMainStatus,MainPID"], capture_output=True, text=True).stdout
    p = dict(l.split("=", 1) for l in r.splitlines() if "=" in l)
    out["processes"][name] = {"alive": p.get("ActiveState") == "active", "enabled": p.get("UnitFileState") == "enabled",
                              "restarts": int(p.get("NRestarts") or 0), "pid": int(p.get("MainPID") or 0) or None,
                              "blocked": p.get("ActiveState") != "active" and p.get("ExecMainStatus") == "75"}
try:
    d = sqlite3.connect("file:%s?mode=ro" % place(root, "events.db"), uri=True, timeout=3)
    out["events"], out["last_event"] = d.execute("SELECT COUNT(*), MAX(CAST(strftime('%s', ts) AS INTEGER)) FROM radio_events").fetchone()
    d.close()
except sqlite3.Error:
    out["events"] = None
try:
    out["queue"] = sum(n.endswith(".seg") for n in os.listdir(place(root, ".local-segment-spool")))
except OSError:
    out["queue"] = 0
digest = hashlib.sha256()
try:
    with open(os.path.join(root, "deploy/profiles/pi.files")) as f:
        names = [l.strip().lstrip("/") for l in f if l.strip() and not l.startswith("#")]
    for name in names:
        digest.update(name.encode() + b"\0")
        try:
            with open(os.path.join(root, name), "rb") as f:
                digest.update(hashlib.sha256(f.read()).digest())
        except OSError:
            digest.update(b"missing")
    out["code"] = digest.hexdigest()[:12]
except OSError:
    out["code"] = None
try:
    with open("/proc/asound/pcm") as f:
        out["audio"] = any("capture" in l for l in f)
except OSError:
    out["audio"] = False
try:
    with open(place(root, ".local-commit")) as f:
        out["commit"] = f.read(40)
except OSError:
    out["commit"] = None
out["disk_free"] = shutil.disk_usage(root).free
try:
    with open("/sys/class/thermal/thermal_zone0/temp") as f:
        out["temp_c"] = round(int(f.read()) / 1000, 1)
except (OSError, ValueError):
    out["temp_c"] = None
out["uptime_s"] = time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else None
try:
    out["load"], out["cpus"] = round(os.getloadavg()[0], 2), os.cpu_count()
except OSError:
    out["load"], out["cpus"] = None, os.cpu_count()
try:   # пам'ять: усього й доступно, байти
    with open("/proc/meminfo") as f:
        mem = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in f if l.startswith(("MemTotal:", "MemAvailable:"))}
    out["mem_total"], out["mem_available"] = mem.get("MemTotal"), mem.get("MemAvailable")
except (OSError, ValueError, IndexError):
    out["mem_total"] = out["mem_available"] = None
try:   # біти vcgencmd: 0 — недонапруга зараз, 2 — частоту знижено зараз, 16/18 — траплялося від увімкнення
    r = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2).stdout
    out["throttled"] = int(r.strip().split("=")[1], 16)
except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
    out["throttled"] = None
print(json.dumps(out))
'''


def code_hash(root=ROOT):
    """Той самий підсумок, що REMOTE рахує на Pi: файли, які їй призначено."""
    digest = hashlib.sha256()
    names = (root / "deploy/profiles/pi.files").read_text(encoding="utf-8").splitlines()
    for name in (n.strip().lstrip("/") for n in names if n.strip() and not n.startswith("#")):
        digest.update(name.encode() + b"\0")
        try:
            digest.update(hashlib.sha256((root / name).read_bytes()).digest())
        except OSError:
            digest.update(b"missing")
    return digest.hexdigest()[:12]


def commit(root=ROOT):
    try:
        done = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def local(db_path, root=ROOT):
    from shared.event_store import get_db
    from shared.r345_control import Control
    running = Control(place(root, ".radio345-launcher")).read()
    processes = {n: {"alive": bool(p.get("alive")), "enabled": p.get("wanted", True), "restarts": p.get("restarts", 0),
                     "blocked": bool(p.get("blocked")), "pid": p.get("pid")}
                 for n, p in (running or {}).get("processes", {}).items()}
    with get_db(db_path) as db:
        events, last = db.execute("SELECT COUNT(*), MAX(CAST(strftime('%s', ts) AS INTEGER)) FROM radio_events").fetchone()
    spool = Path(os.environ.get("RADIO_SPOOL_DIR", "").strip() or place(root, ".local-segment-spool"))
    return {"reachable": True, "profile": (running or {}).get("profile"), "processes": processes,
            "events": events, "last_event": last,
            "queue": sum(1 for _ in spool.glob("*.seg")) if spool.is_dir() else 0,
            "code": code_hash(root), "commit": commit(root), "disk_free": shutil.disk_usage(root).free}


# Що панель може вмикати й зупиняти. Під systemd дозволи — deploy/hub/control.sh; панель під r345 не зупиняє сама себе.
SYSTEMD_CONTROLLED = ("node", "asr", "bot", "panel", "api", "tunnel")
R345_CONTROLLED = ("node", "asr", "bot", "api", "tunnel")


class Refused(Exception):
    """Дію відхилено; текст показується оператору."""


def host_name():
    return socket.gethostname().split(".")[0] or None


class _Cached:
    def __init__(self, root, clock):
        self.root, self.clock = Path(root), clock
        self.lock, self._at, self._data = threading.Lock(), float("-inf"), None

    def read(self, fresh=False):
        with self.lock:
            if self._data is None or self.clock() - self._at >= (WATCH_S if fresh else FRESH_S):
                self._data = {"mac": None, "pi": None, self.KIND: self._state(), "self": self.KIND, "host": host_name(),
                              "at": time.time()}
                self._at = self.clock()
            return self._data

    def _forget(self):
        with self.lock:
            self._at = float("-inf")

    def _own(self, device):
        if device != self.KIND:
            raise Refused("Панель керує лише своїм пристроєм")

    def audio(self, device):
        from shared import audio_choice
        self._own(device)
        return audio_choice.listing(self.root)

    def save_audio(self, device, values, revision):
        from shared import audio_choice
        self._own(device)
        result = audio_choice.write(self.root, values, revision)
        self._push()
        return result

    def save_highpass(self, device, enabled):
        from shared import audio_choice
        self._own(device)
        result = audio_choice.set_highpass(self.root, enabled)
        self._push()
        return result

    def save_mixer(self, device, gain=None, agc=None):
        from shared import audio_choice
        self._own(device)
        result = audio_choice.set_mixer(self.root, gain, agc)
        self._push()
        return result

    def _push(self):
        """Вузол бази не читає: нове значення — одразу в його control.json, до перезапуску ефіру."""
        from types import SimpleNamespace
        import config
        from server.node_bridge import push_settings
        from server.node_control import directory
        from shared.paths import place
        try:
            push_settings(place(Path(self.root), "events.db"), directory(SimpleNamespace(BASE_DIR=self.root)), config)
        except (OSError, ValueError, sqlite3.Error):
            pass   # міст розпізнавання все одно перешле за кілька секунд


class ThisPi(_Cached):
    """Служби під systemd (deploy/hub). Права — вузьке правило polkit (deploy/hub/control.sh), не sudo."""
    KIND = "pi"

    def __init__(self, root, run=subprocess.run, clock=time.monotonic):
        super().__init__(root, clock)
        self.run = run

    def _state(self):
        folder = os.path.relpath(self.root, Path.home())
        try:
            done = self.run([sys.executable, "-I", "-", folder, ",".join(UNITS)], input=REMOTE, capture_output=True, text=True,
                            timeout=STATE_TIMEOUT_S)
            return {"reachable": True, **json.loads(done.stdout.strip().splitlines()[-1])}
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
            return {"reachable": False, "error": "Не вдалося прочитати стан служб"}

    def act(self, device, process, verb):
        self._own(device)
        if process not in SYSTEMD_CONTROLLED or verb not in ("start", "stop", "restart") or (process, verb) == ("panel", "stop"):
            raise Refused("Невідома дія")
        command = ["systemctl", "--no-ask-password", verb, f"radio345-{process}"]
        if process == "panel":
            command.insert(1, "--no-block")   # перезапускаємо себе
        try:
            done = self.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=45)
        except (OSError, subprocess.TimeoutExpired):
            raise Refused("Служба не відповіла вчасно; перевірте стан") from None
        finally:
            self._forget()
        if done.returncode:
            denied = any(w in (done.stderr or "").lower() for w in ("authentication", "access denied", "not authorized", "permission"))
            raise Refused("Немає дозволу: один раз sudo sh deploy/hub/control.sh" if denied else "Дію не виконано; перевірте стан")


class ThisMac(_Cached):
    """Служби під лаунчером r345."""
    KIND = "mac"

    def __init__(self, db_path, root=ROOT, clock=time.monotonic):
        super().__init__(root, clock)
        self.db_path = db_path

    def _state(self):
        return local(self.db_path, self.root)

    def act(self, device, process, verb):
        from shared.r345_control import VERBS, Control
        self._own(device)
        if process not in R345_CONTROLLED or verb not in VERBS:
            raise Refused("Невідома дія")
        control = Control(place(self.root, ".radio345-launcher"))
        running = control.read()
        if running is None:
            raise Refused("Службами керує не r345")
        if process not in running["processes"]:
            raise Refused(f"Профіль {running.get('profile')} не має цього процесу")
        control.request(verb, [process])
        self._forget()
