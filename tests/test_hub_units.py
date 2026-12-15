"""Служби Pi: Mini App відкривається лише явно, замок бази й порти не змінюються."""
import re
from pathlib import Path

import radio345

HUB = Path(__file__).resolve().parent.parent / "deploy" / "hub"
SYSTEM_UNITS = {"radio345-wifi", "radio345-upgrade", "radio345-upgrade-check", "radio345-units",   # root і системний Python: не процеси r345
                "radio345-setup",   # режим налаштування свіжої Pi: лише до Tailscale, не процес r345
                "radio345-beacon.user"}   # маячок Bluetooth: служба користувача на системному Python


def test_every_unit_runs_profile_process():
    commands = {c for c in ("-m " + v[1] for v in radio345.COMMANDS.values())}
    units = {p.stem: p.read_text(encoding="utf-8") for p in HUB.glob("*.service") if p.stem not in SYSTEM_UNITS}
    assert set(units) == set(radio345.UNITS)
    for text in units.values():
        assert re.search(r"^ExecStart=@ROOT@/\.venv/bin/python (-m \S+)$", text, re.M).group(1) in commands
        assert "NoNewPrivileges=yes" in text and "User=@USER@" in text


def test_setup_unit_runs_only_when_needed():
    text = (HUB / "radio345-setup.service").read_text(encoding="utf-8")
    assert "ExecCondition=@ROOT@/.venv/bin/python -m server.setup_mode --needed" in text
    assert re.search(r"^ExecStart=@ROOT@/\.venv/bin/python -m server\.setup_mode$", text, re.M)
    assert "Restart=on-failure" in text and "NoNewPrivileges=yes" in text and "User=@USER@" in text


def test_wifi_unit_uses_only_system_python():
    text = (HUB / "radio345-wifi.service").read_text(encoding="utf-8")
    assert re.search(r"^ExecStart=/usr/bin/python3 -m server\.wifi_setup$", text, re.M)
    assert "User=" not in text and ".venv" not in text.split("[Service]")[1]


def test_upgrade_units_are_oneshot_and_only_started_by_panel():
    for name in ("radio345-upgrade", "radio345-upgrade-check"):
        text = (HUB / f"{name}.service").read_text(encoding="utf-8")
        assert "Type=oneshot" in text and "[Install]" not in text and "/usr/bin/python3 -m server.system_upgrade" in text
    rules = (HUB / "control.sh").read_text(encoding="utf-8")
    assert 'return verb == "start" ? polkit.Result.YES' in rules
    script = (HUB / "install.sh").read_text(encoding="utf-8")
    assert "enable --now radio345-upgrade-check.timer" in script and "restart radio345-upgrade" not in script


def test_public_access_is_explicit():
    profile = radio345.load_profile("pi")
    assert set(profile["manual"]) == {"api", "tunnel"}
    assert radio345.selected(profile) == [n for n in radio345.COMMANDS if n in ("node", "asr", "bot", "panel")]
    script = (HUB / "install.sh").read_text(encoding="utf-8")
    default = re.search(r'"" \) ?|""\) units="([^"]+)"', script).group(1)
    # Служби стоять на кожній Pi, але публічна адреса — лише з позначкою кнопки майстра (ExecCondition).
    assert "radio345-tunnel" in default
    assert "ExecCondition=/usr/bin/test -f @ROOT@/.local-data/node/miniapp-on" in (HUB / "radio345-tunnel.service").read_text(encoding="utf-8")


def test_import_stops_everything_that_opens_database():
    script = (HUB / "import.sh").read_text(encoding="utf-8")
    before = script.split('mv "$root')[0].split("for f in")[0]
    for unit in ("radio345-api", "radio345-panel", "radio345-asr", "radio345-bot", "radio345-node"):
        assert re.search(rf"systemctl stop [^\n]*{unit}", before)


def test_bot_is_its_own_service_and_reaches_old_installs():
    unit = (HUB / "radio345-bot.service").read_text(encoding="utf-8")
    assert "-m server.bot_service" in unit and "RestartPreventExitStatus=75" in unit
    assert "bot" not in (HUB / "radio345-asr.service").read_text(encoding="utf-8").split("Description=")[1].split("\n")[0]
    script = (HUB / "install.sh").read_text(encoding="utf-8")
    assert "systemctl enable --now radio345-bot" in script.split("--units)")[1].split(";;")[0]
