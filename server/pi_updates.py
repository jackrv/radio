"""Картка «Оновлення» панелі Pi: код radio345 з GitHub, система (apt) і перезавантаження.

Код: ~/radio345-hub — git-копія GitHub лише з файлами профілю pi (deploy/hub/git-setup.sh один раз);
оновлює MacUpdate (лише вперед, перевірка імпорту, відкат). Система: панель лише запускає
root-служби radio345-upgrade(-check) через polkit і читає їхній стан (server/system_upgrade.py).
"""
from __future__ import annotations

import getpass
import json
import subprocess
import sys
from pathlib import Path

from server import system_upgrade
from server.mac_update import MacUpdate, UpdateError
from shared.paths import place

# Служби, які перезапускаються після оновлення коду; панель — останньою, без очікування.
RESTART = ("node", "asr", "bot", "api", "tunnel", "wifi")
RUNNING = {"active", "activating", "deactivating", "reloading"}
DENIED = ("authentication", "access denied", "not authorized", "permission", "interactive")
SETUP_HINT = "один раз sudo sh deploy/hub/control.sh"


class PiCodeUpdate(MacUpdate):
    MANIFEST = "deploy/profiles/pi.files"

    def __init__(self, root, run=subprocess.run, **kw):
        root = Path(root)
        venv = root / ".venv" / "bin" / "python"
        super().__init__(root, run=run, python=str(venv) if venv.exists() else sys.executable, **kw)

    def is_git(self) -> bool:
        return (self.root / ".git").is_dir()

    def read(self):
        if not self.is_git():
            return {"phase": "idle", "active": False, "available": None, "git": False}
        return {**super().read(), "git": True, "commit": self.git("rev-parse", "HEAD")}

    def precheck(self):
        if not self.is_git():
            raise UpdateError("Код ще не під'єднано до GitHub: один раз sh deploy/hub/git-setup.sh")
        try:
            super().precheck()
        except UpdateError as exc:
            if "незакомічені" not in str(exc):
                raise
            raise UpdateError("Змінено файли git-копії (старі копії поза профілем?): sh deploy/hub/git-clean-stale.sh") from None

    def requirements(self):
        return "deploy/requirements/hub.txt"

    def changed_units(self) -> list[str]:
        """Файли служб, що відрізняються від установлених: потрібен install.sh --units (root)."""
        user, out = getpass.getuser(), []
        for source in sorted((self.root / "deploy" / "hub").glob("radio345-*.service")):
            installed = self.UNITS_DIR / source.name
            if not installed.exists():
                continue
            want = source.read_text(encoding="utf-8").replace("@USER@", user).replace("@ROOT@", str(self.root))
            if installed.read_text(encoding="utf-8") != want:
                out.append(source.stem.removeprefix("radio345-"))
        return out

    UNITS_DIR = Path("/etc/systemd/system")
    # Мають стояти на кожній Pi з розпізнаванням; бракує — їх ставить radio345-units (install.sh --units).
    EXPECTED = ("bot", "api", "tunnel", "units")

    def missing_units(self) -> list[str]:
        if not (self.UNITS_DIR / "radio345-asr.service").exists():
            return []
        return [n for n in self.EXPECTED if not (self.UNITS_DIR / f"radio345-{n}.service").exists()]

    def refresh_units(self) -> list[str]:
        """Змінені чи відсутні файли служб ставить root-служба radio345-units (polkit дозволяє лише start).
        Повертає, що лишилося: без неї самої — один раз sudo sh deploy/hub/install.sh --units."""
        pending = self.changed_units() + self.missing_units()
        if not pending or not (self.UNITS_DIR / "radio345-units.service").exists():
            return pending
        self.systemctl("start", "radio345-units", timeout=300)
        return self.changed_units() + self.missing_units()

    def restart(self, changed):
        head = self.git("rev-parse", "HEAD")
        if head:
            target = Path(place(self.root, ".local-commit"))
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            target.write_text(head + "\n", encoding="utf-8")
        units, failed = self.refresh_units(), []
        for name in RESTART:
            unit = f"radio345-{name}"
            if self.systemctl("is-active", "--quiet", unit).returncode != 0:
                continue
            if self.systemctl("restart", unit, timeout=60).returncode:
                failed.append(name)
        self.systemctl("--no-block", "restart", "radio345-panel")   # себе — останньою
        return {"units": units, "restart_failed": failed}

    def systemctl(self, *args, timeout=30):
        try:
            return self.run(["systemctl", "--no-ask-password", *args], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return subprocess.CompletedProcess(args, 1, "", str(exc))


class SystemUpdates:
    """Стан apt і запуск root-служб; сама панель apt не викликає."""

    UNITS = {"check": "radio345-upgrade-check.service", "upgrade": "radio345-upgrade.service"}

    def __init__(self, run=subprocess.run, state=system_upgrade.STATE):
        self.run, self.state = run, state

    def installed(self) -> bool:
        return Path("/etc/systemd/system", self.UNITS["upgrade"]).exists()

    def read(self) -> dict:
        state = system_upgrade.load(self.state)
        running = {k: self.active(u) for k, u in self.UNITS.items()}
        if running["upgrade"]:
            state["phase"] = "upgrading"
        elif running["check"]:
            state["phase"] = "checking"
        elif state.get("phase") in ("checking", "upgrading"):
            state.update(phase="failed", error="Перевірку перервано; спробуйте ще раз")
        reboot = bool(state.get("reboot_boot_id")) and state.get("reboot_boot_id") == system_upgrade.boot_id()
        state["reboot_required"] = reboot or Path("/run/reboot-required").exists()
        state["installed"] = self.installed()
        state.pop("reboot_boot_id", None)
        return state

    def active(self, unit) -> bool:
        """Oneshot-служба весь час роботи — «activating», не «active» (перевірено на Pi 10.12)."""
        try:
            done = self.run(["systemctl", "is-active", unit], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return (done.stdout or "").strip() in RUNNING

    def start(self, kind: str) -> None:
        if not self.installed():
            raise UpdateError("Служби оновлення системи не встановлено: один раз sudo sh deploy/hub/install.sh --updates")
        if any(self.active(u) for u in self.UNITS.values()):
            raise UpdateError("Перевірка чи оновлення вже триває")
        self._call(["systemctl", "--no-ask-password", "--no-block", "start", self.UNITS[kind]])

    def reboot(self) -> None:
        self._call(["systemctl", "--no-ask-password", "reboot"])

    def _call(self, command):
        try:
            done = self.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            raise UpdateError("systemd не відповів вчасно") from None
        if done.returncode:
            denied = any(w in (done.stderr or "").lower() for w in DENIED)
            raise UpdateError(f"Немає дозволу: {SETUP_HINT}" if denied else "Дію не виконано; перевірте стан")


def main(argv) -> int:
    """`python -m server.pi_updates update`: те саме, що кнопка «Оновити» панелі Pi, синхронно; ./r345 update pi з Mac кличе по SSH.
    Останній рядок виводу — JSON стану."""
    if argv[1:] != ["update"]:
        print("Використання: python -m server.pi_updates update", file=sys.stderr)
        return 2
    code = PiCodeUpdate(Path(__file__).resolve().parent.parent)
    try:
        code.precheck()
    except UpdateError as exc:
        code.state = {"phase": "failed", "error": str(exc)}
    else:
        code.update()
    print(json.dumps(code.state, ensure_ascii=False))
    return 0 if code.state.get("phase") == "done" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
