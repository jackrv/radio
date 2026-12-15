import json
import subprocess
import sys

import pytest

from server import pi_updates, system_upgrade
from server.mac_update import UpdateError

SIMULATION = """NOTE: This is only a simulation!
Inst tailscale [1.90.0] (1.92.0 Tailscale:stable [arm64])
Inst libexample1 [2.0-1] (2.0-2 Debian:13/stable [arm64])
Inst linux-image-rpi-2712 (1:6.12.50-1+rpt1 Raspberry Pi Foundation:stable [arm64])
Conf tailscale (1.92.0 Tailscale:stable [arm64])
"""


def test_parse_simulation_and_reboot():
    found = system_upgrade.parse_simulation(SIMULATION)
    assert found[0] == {"name": "tailscale", "current": "1.90.0", "new": "1.92.0"}
    assert found[2]["current"] == "" and len(found) == 3
    assert system_upgrade.needs_reboot([p["name"] for p in found])
    assert not system_upgrade.needs_reboot(["tailscale", "libexample1"])


class FakeApt:
    def __init__(self, update_ok=True, upgrade_ok=True):
        self.update_ok, self.upgrade_ok, self.calls = update_ok, upgrade_ok, []

    def __call__(self, args, timeout=0):
        self.calls.append(args)
        if args[0] == "dpkg-query":
            return subprocess.CompletedProcess(args, 0, "1.90.0", "")
        if "update" in args:
            return subprocess.CompletedProcess(args, 0 if self.update_ok else 100, "", "E: Could not resolve host")
        if "-s" in args:
            upgraded = any("-y" in c for c in self.calls)
            return subprocess.CompletedProcess(args, 0, "" if upgraded else SIMULATION, "")
        return subprocess.CompletedProcess(args, 0 if self.upgrade_ok else 100, "", "E: dpkg was interrupted")


def test_check_and_upgrade_write_state(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    apt = FakeApt()
    monkeypatch.setattr(system_upgrade, "run", apt)
    monkeypatch.setattr(system_upgrade, "boot_id", lambda: "boot-1")
    checked = system_upgrade.check(state)
    assert checked["phase"] == "idle" and len(checked["packages"]) == 3
    assert checked["tailscale"] == {"installed": "1.90.0", "available": "1.92.0"}
    assert state.stat().st_mode & 0o777 == 0o644

    done = system_upgrade.upgrade(state)
    assert done["phase"] == "done" and done["upgraded"] == 3 and done["packages"] == []
    assert done["reboot_boot_id"] == "boot-1"
    assert any("full-upgrade" in c and "-y" in c for c in apt.calls)


def test_failed_update_keeps_reason(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    monkeypatch.setattr(system_upgrade, "run", FakeApt(update_ok=False))
    out = system_upgrade.upgrade(state)
    assert out["phase"] == "failed" and "інтернету" in out["error"] and "resolve" in out["detail"]
    monkeypatch.setattr(system_upgrade, "run", FakeApt(upgrade_ok=False))
    assert system_upgrade.upgrade(state)["phase"] == "failed"


class FakeSystemctl:
    def __init__(self, active=(), code=0, stderr=""):
        self.active, self.code, self.stderr, self.calls = set(active), code, stderr, []
        self.oneshot = "active"

    def __call__(self, args, **kw):
        self.calls.append(args)
        if "is-active" in args:
            state = self.oneshot if args[-1] in self.active else "inactive"
            return subprocess.CompletedProcess(args, 0 if state == "active" else 3, state + "\n", "")
        return subprocess.CompletedProcess(args, self.code, "", self.stderr)


def test_system_read_phases_and_reboot(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    system_upgrade.save({"phase": "upgrading", "reboot_boot_id": "boot-1"}, state)
    monkeypatch.setattr(system_upgrade, "boot_id", lambda: "boot-1")
    run = FakeSystemctl(active={"radio345-upgrade.service"})
    run.oneshot = "activating"          # так systemd показує oneshot, поки він працює
    updates = pi_updates.SystemUpdates(run=run, state=state)
    assert updates.read()["phase"] == "upgrading"
    run.active.clear()
    out = updates.read()
    assert out["phase"] == "failed" and out["reboot_required"] and "reboot_boot_id" not in out
    monkeypatch.setattr(system_upgrade, "boot_id", lambda: "boot-2")
    assert not updates.read()["reboot_required"] or pi_updates.Path("/run/reboot-required").exists()


def test_system_start_and_permissions(tmp_path, monkeypatch):
    run = FakeSystemctl()
    updates = pi_updates.SystemUpdates(run=run, state=tmp_path / "s.json")
    monkeypatch.setattr(updates, "installed", lambda: False)
    with pytest.raises(UpdateError, match="--updates"):
        updates.start("check")
    monkeypatch.setattr(updates, "installed", lambda: True)
    updates.start("upgrade")
    assert run.calls[-1][-1] == "radio345-upgrade.service" and "--no-block" in run.calls[-1]
    run.active.add("radio345-upgrade-check.service")
    with pytest.raises(UpdateError, match="триває"):
        updates.start("upgrade")
    denied = pi_updates.SystemUpdates(run=FakeSystemctl(code=1, stderr="Access denied"), state=tmp_path / "s.json")
    with pytest.raises(UpdateError, match="control.sh"):
        denied.reboot()


def test_code_update_without_git(tmp_path):
    code = pi_updates.PiCodeUpdate(tmp_path)
    assert code.read() == {"phase": "idle", "active": False, "available": None, "git": False}
    with pytest.raises(UpdateError, match="git-setup.sh"):
        code.precheck()


def test_code_restart_order_and_changed_units(tmp_path, monkeypatch):
    hub = tmp_path / "deploy" / "hub"
    hub.mkdir(parents=True)
    (hub / "radio345-node.service").write_text("ExecStart=@ROOT@/x\n")
    run = FakeSystemctl(active={"radio345-node", "radio345-wifi"})
    code = pi_updates.PiCodeUpdate(tmp_path, run=run)
    monkeypatch.setattr(code, "git", lambda *a, **k: "abc123")
    monkeypatch.setattr(code, "changed_units", lambda: ["node"])
    out = code.restart(["server/radio_node.py"])
    restarted = [c[-1] for c in run.calls if "restart" in c]
    assert restarted == ["radio345-node", "radio345-wifi", "radio345-panel"]
    assert "--no-block" in run.calls[-1] and out == {"units": ["node"], "restart_failed": []}
    assert pi_updates.Path(pi_updates.place(tmp_path, ".local-commit")).read_text() == "abc123\n"


def test_cli_prints_state_as_last_line(tmp_path, monkeypatch, capsys):
    """./r345 update pi з Mac читає останній рядок: стан оновлення Pi."""
    monkeypatch.setattr(pi_updates.PiCodeUpdate, "precheck", lambda self: None)
    monkeypatch.setattr(pi_updates.PiCodeUpdate, "update", lambda self: setattr(self, "state", {"phase": "done", "changed": False}))
    assert pi_updates.main(["x", "update"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == {"phase": "done", "changed": False}

    def refuse(self):
        raise UpdateError("Код не на гілці main")
    monkeypatch.setattr(pi_updates.PiCodeUpdate, "precheck", refuse)
    assert pi_updates.main(["x", "update"]) == 1
    assert "main" in json.loads(capsys.readouterr().out.strip().splitlines()[-1])["error"]
    assert pi_updates.main(["x"]) == 2


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def test_git_setup_removes_stale_files_outside_profile(tmp_path):
    """10.12 на Pi: старі копії docs/ і tools/ з передач Mac git показував «зміненими», оновлення відмовляло."""
    root = pi_updates.Path(__file__).resolve().parent.parent
    src = tmp_path / "src"
    (src / "deploy/hub").mkdir(parents=True)
    (src / "deploy/profiles").mkdir(parents=True)
    (src / "docs").mkdir()
    for name in ("git-setup.sh", "git-clean-stale.sh"):
        (src / "deploy/hub" / name).write_text((root / "deploy/hub" / name).read_text())
    (src / "deploy/profiles/pi.files").write_text("# профіль\n/app.py\n/deploy/hub/git-setup.sh\n/deploy/hub/git-clean-stale.sh\n/deploy/profiles/pi.files\n")
    (src / "app.py").write_text("new\n")
    (src / "docs/notes.md").write_text("new docs\n")
    git(tmp_path, "init", "-q", "-b", "main", str(src))
    git(src, "add", "-A")
    git(src, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "synthetic")
    hub = tmp_path / "hub"
    (hub / "deploy/hub").mkdir(parents=True)
    (hub / "docs").mkdir()
    (hub / "deploy/hub/git-setup.sh").write_text((src / "deploy/hub/git-setup.sh").read_text())
    (hub / "app.py").write_text("old\n")
    (hub / "docs/notes.md").write_text("stale copy\n")
    (hub / ".env").write_text("SECRET=synthetic\n")
    done = subprocess.run(["sh", "deploy/hub/git-setup.sh", str(src)], cwd=hub, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert git(hub, "status", "--porcelain", "--untracked-files=no") == ""
    assert (hub / "app.py").read_text() == "new\n" and not (hub / "docs/notes.md").exists()
    assert (hub / ".env").read_text() == "SECRET=synthetic\n"


def test_dirty_checkout_points_to_cleanup(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    code = pi_updates.PiCodeUpdate(tmp_path)
    monkeypatch.setattr(code, "git", lambda *a, **k: "main" if "--abbrev-ref" in a else " M docs/notes.md")
    with pytest.raises(UpdateError, match="git-clean-stale.sh"):
        code.precheck()


def test_pi_profile_has_every_panel_file():
    # Панель на Pi бере лише файли профілю: новий модуль поза ним — 404, і панель не стартує.
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    listed = {line.strip().lstrip("/") for line in (root / "deploy/profiles/pi.files").read_text().splitlines()
              if line.strip() and not line.startswith("#")}
    tracked = subprocess.run(["git", "ls-files", "local_admin"], cwd=root, capture_output=True, text=True, check=True).stdout.split()
    missing = [name for name in tracked if name.endswith((".js", ".css", ".html")) and name not in listed]
    assert missing == []


def test_changed_or_missing_units_are_installed_by_root_oneshot(tmp_path, monkeypatch):
    """Оновлення коду саме ставить файли служб через radio345-units; без неї — лишається підказка sudo."""
    hub, etc = tmp_path / "deploy" / "hub", tmp_path / "etc"
    hub.mkdir(parents=True)
    etc.mkdir()
    for name in ("asr", "bot", "api", "tunnel", "units"):
        (hub / f"radio345-{name}.service").write_text(f"{name} @ROOT@\n")
    (etc / "radio345-asr.service").write_text("old\n")
    code = pi_updates.PiCodeUpdate(tmp_path)
    monkeypatch.setattr(code, "UNITS_DIR", etc)
    assert code.refresh_units() == ["asr", "bot", "api", "tunnel", "units"], "без radio345-units — лише підказка"

    def install(args, **kw):   # те, що робить install.sh --units
        if args[-2:] == ["start", "radio345-units"]:
            for source in hub.iterdir():
                (etc / source.name).write_text(source.read_text().replace("@ROOT@", str(tmp_path)))
        return subprocess.CompletedProcess(args, 0, "", "")
    (etc / "radio345-units.service").write_text("units\n")
    code.run = install
    assert code.refresh_units() == []
    code.run = FakeSystemctl()
    assert code.refresh_units() == [] and code.run.calls == [], "усе на місці — root-службу не чіпаємо"
