"""Пристрій у панелі: лише свій, стан лише читанням, керування — вузьким переліком дій."""
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from server import devices as d


def device(**alive):
    return {"reachable": True, "processes": {n: {"alive": v} for n, v in alive.items()}, "code": "c"}


@pytest.mark.skipif(sys.platform != "darwin" and not sys.platform.startswith("linux"), reason="POSIX")
def test_state_script_reads_database_and_never_writes(tmp_path):
    import sqlite3
    home, root = tmp_path, tmp_path / "hub"
    (root / "deploy/profiles").mkdir(parents=True)
    (root / "deploy/profiles/pi.files").write_text("# x\n/a.py\n")
    (root / "a.py").write_text("1")
    db = sqlite3.connect(root / "events.db")
    db.execute("CREATE TABLE radio_events(ts TEXT)")
    db.execute("INSERT INTO radio_events VALUES('2026-11-24 10:00:00')")
    db.commit()
    db.close()
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "systemctl"
    fake.write_text("#!/bin/sh\necho ActiveState=active; echo UnitFileState=enabled; echo NRestarts=2; echo MainPID=77\n")
    fake.chmod(0o755)
    before = {p.name: p.stat().st_mtime_ns for p in root.iterdir()}
    done = subprocess.run([sys.executable, "-", "hub", "asr"], input=d.REMOTE, capture_output=True, text=True,
                          env={"HOME": str(home), "PATH": f"{tmp_path}/bin:/usr/bin:/bin"})
    data = json.loads(done.stdout)
    assert data["events"] == 1 and data["last_event"] and data["processes"]["asr"] == {"alive": True, "enabled": True, "restarts": 2, "pid": 77, "blocked": False}
    assert data["code"] == d.code_hash(root) and data["queue"] == 0
    assert data["cpus"] and {"load", "mem_total", "mem_available", "throttled"} <= data.keys(), "стан заліза для «Огляду»"
    assert before == {p.name: p.stat().st_mtime_ns for p in root.iterdir()}


def test_result_is_cached(monkeypatch, tmp_path):
    calls, clock = [], [0.0]
    monkeypatch.setattr(d, "local", lambda db, root: calls.append(1) or device(asr=True))
    state = d.ThisMac("x", tmp_path, clock=lambda: clock[0])
    data = state.read()
    assert data["self"] == "mac" and data["pi"] is None and data["mac"]["processes"]["asr"]["alive"]
    state.read()
    clock[0] = d.FRESH_S
    state.read()
    assert len(calls) == 2


def ssh(code=0, stderr=""):
    seen = []

    def run(command, **kwargs):
        seen.append(command)
        return SimpleNamespace(returncode=code, stdout="", stderr=stderr)
    run.seen = seen
    return run


def test_r345_panel_cannot_stop_itself_and_needs_r345(tmp_path):
    state = d.ThisMac("x", tmp_path)
    for device, process in (("mac", "panel"), ("mac", "worker"), ("pi", "asr")):
        with pytest.raises(d.Refused):
            state.act(device, process, "stop")
    with pytest.raises(d.Refused, match="не r345"):
        state.act("mac", "asr", "stop")


def test_pi_panel_controls_only_its_own_services(tmp_path):
    run = ssh()
    pi = d.ThisPi(tmp_path, run=run)
    pi.act("pi", "asr", "stop")
    pi.act("pi", "panel", "restart")
    assert run.seen == [["systemctl", "--no-ask-password", "stop", "radio345-asr"],
                        ["systemctl", "--no-block", "--no-ask-password", "restart", "radio345-panel"]]
    for device, process, verb in (("mac", "asr", "stop"), ("pi", "ssh", "stop"), ("pi", "asr", "mask"), ("pi", "panel", "stop")):
        with pytest.raises(d.Refused):
            pi.act(device, process, verb)
    assert len(run.seen) == 2
    with pytest.raises(d.Refused, match="control.sh"):
        d.ThisPi(tmp_path, run=ssh(1, "Interactive authentication required.")).act("pi", "asr", "stop")
    with pytest.raises(d.Refused):
        pi.audio("mac")


def test_pi_panel_reads_its_own_state(tmp_path):
    answer = SimpleNamespace(returncode=0, stdout='{"processes": {"asr": {"alive": true}}}\n', stderr="")
    data = d.ThisPi(tmp_path, run=lambda *a, **k: answer).read()
    assert data["self"] == "pi" and data["mac"] is None and data["pi"]["processes"]["asr"]["alive"]
    broken = d.ThisPi(tmp_path, run=lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="")).read()
    assert broken["pi"]["reachable"] is False


def test_polkit_rule_is_narrow():
    script = (d.ROOT / "deploy/hub/control.sh").read_text(encoding="utf-8")
    rule = script.split("<<RULE")[1].split("RULE")[0]
    assert "manage-units" in rule and "manage-unit-files" not in rule and '["start", "stop", "restart"]' in rule
    assert '"' + '", "'.join(d.SYSTEMD_CONTROLLED) + '"' in rule
