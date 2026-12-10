"""Оновлення системи Pi (apt: Debian, Raspberry Pi, Tailscale, ngrok) за кнопкою панелі.

Від root, лише stdlib системного Python: `python3 -m server.system_upgrade check|upgrade`.
Запускають служби radio345-upgrade-check (таймер раз на добу й кнопка «Перевірити»)
та radio345-upgrade (кнопка «Оновити»). Стан — JSON у STATE, панель лише читає його.
Оновлення безпеки Debian і далі ставить unattended-upgrades сам.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

STATE = Path("/var/lib/radio345-upgrade/state.json")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
APT_ENV = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "LC_ALL": "C"}
LOCK_WAIT = ["-o", "DPkg::Lock::Timeout=300"]
# Після цих пакетів потрібне перезавантаження: ядро, прошивки, бібліотеки, що тримають усі процеси.
REBOOT = re.compile(r"^(linux-image|linux-headers|raspi-firmware|rpi-eeprom|firmware-|libc6$|systemd$|dbus)")
INST = re.compile(r"^Inst (\S+) (?:\[([^\]]+)\] )?\((\S+)")


def parse_simulation(text: str) -> list[dict]:
    """Рядки `Inst пакет [стара] (нова …)` з `apt-get -s full-upgrade`."""
    found = []
    for line in text.splitlines():
        m = INST.match(line)
        if m:
            found.append({"name": m.group(1), "current": m.group(2) or "", "new": m.group(3)})
    return found


def needs_reboot(names) -> bool:
    return any(REBOOT.match(n) for n in names)


def boot_id() -> str:
    try:
        return BOOT_ID.read_text().strip()
    except OSError:
        return ""


def load(path: Path = STATE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(state: dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.chmod(temp, 0o644)
    os.replace(temp, path)


def run(args: list[str], timeout: float = 1800) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=APT_ENV, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(args, 1, "", str(exc))


def installed_version(package: str) -> str:
    done = run(["dpkg-query", "-W", "-f", "${Version}", package], timeout=30)
    return done.stdout.strip() if done.returncode == 0 else ""


def tail(done: subprocess.CompletedProcess, lines: int = 6) -> str:
    text = (done.stderr or done.stdout or "").strip().splitlines()
    return "\n".join(text[-lines:])


def refresh(state: dict) -> bool:
    """apt-get update і список доступних оновлень у state; False — збій, причина в state."""
    done = run(["apt-get", "-q", *LOCK_WAIT, "update"], timeout=900)
    if done.returncode:
        state.update(phase="failed", error="Не вдалося оновити списки пакетів (немає інтернету?)", detail=tail(done))
        return False
    sim = run(["apt-get", "-s", *LOCK_WAIT, "full-upgrade"], timeout=300)
    if sim.returncode:
        state.update(phase="failed", error="apt не зміг порахувати оновлення", detail=tail(sim))
        return False
    packages = parse_simulation(sim.stdout)
    candidate = next((p["new"] for p in packages if p["name"] == "tailscale"), "")
    state.update(packages=packages, checked_at=time.time(),
                 tailscale={"installed": installed_version("tailscale"), "available": candidate})
    return True


def check(path: Path = STATE) -> dict:
    state = load(path)
    state.update(phase="checking", started_at=time.time(), error="", detail="")
    save(state, path)
    if refresh(state):
        state["phase"] = "idle"
    save(state, path)
    return state


def upgrade(path: Path = STATE) -> dict:
    state = load(path)
    state.update(phase="upgrading", started_at=time.time(), error="", detail="")
    save(state, path)
    if not refresh(state):
        save(state, path)
        return state
    names = [p["name"] for p in state.get("packages", [])]
    done = run(["apt-get", "-y", "-q", *LOCK_WAIT, "-o", "Dpkg::Options::=--force-confdef",
                "-o", "Dpkg::Options::=--force-confold", "full-upgrade"], timeout=3600)
    if done.returncode:
        state.update(phase="failed", error="Оновлення системи не завершилося", detail=tail(done))
    else:
        state.update(phase="done", finished_at=time.time(), upgraded=len(names))
        if needs_reboot(names):
            state["reboot_boot_id"] = boot_id()
        refresh(state)              # що лишилося після оновлення
        if state["phase"] == "failed":
            state["phase"] = "done"     # саме оновлення пройшло; повторна перевірка — не причина тривоги
    save(state, path)
    return state


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in ("check", "upgrade"):
        print("Використання: python3 -m server.system_upgrade check|upgrade", file=sys.stderr)
        return 2
    state = check() if argv[1] == "check" else upgrade()
    print(f"{state.get('phase')}: оновлень {len(state.get('packages', []))}{' · ' + state['error'] if state.get('error') else ''}")
    return 1 if state.get("phase") == "failed" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
