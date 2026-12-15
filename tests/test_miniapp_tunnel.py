"""Тунель Mini App (Tailscale Funnel): адреса свого пристрою, посилання на дозвіл, публічно — тільки явно."""
import json
import stat
import sys
import threading
import time
from pathlib import Path

import radio345
from server import miniapp_tunnel as t
from tools import profiles

URL = "https://box.example-net.ts.net"
STATUS = {"Self": {"DNSName": "box.example-net.ts.net."}}


def fake_tailscale(tmp_path, body):
    path = tmp_path / "tailscale"
    path.write_text(f"#!{sys.executable}\nimport sys,time\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def start(tmp_path, executable, stop, lines, **kwargs):
    result = []
    options = {"root": tmp_path, "reachable": lambda: True, "url_fn": lambda: URL, "open_fn": lambda url: True, **kwargs}
    thread = threading.Thread(target=lambda: result.append(t.run(executable, stop, lines.append, **options)), daemon=True)
    thread.start()
    return thread, result


def until(check, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not check():
        time.sleep(0.02)
    return check()


def test_address_comes_from_tailscale_name():
    assert t.public_url(STATUS) == URL
    assert t.public_url({}) is None and t.public_url({"Self": {"DNSName": "bad name"}}) is None
    assert t.funnel_open(URL, {"AllowFunnel": {"box.example-net.ts.net:443": True}})
    assert not t.funnel_open(URL, {"AllowFunnel": {"other.example-net.ts.net:443": True}})
    foreground = {"Foreground": {"18fc": {"AllowFunnel": {"box.example-net.ts.net:443": True}}}}
    assert t.funnel_open(URL, foreground), "вивід Tailscale 1.106 для funnel у передньому плані"


def test_runs_funnel_reports_open_and_closes_on_stop(tmp_path):
    marker = tmp_path / "args"
    cli = fake_tailscale(tmp_path, f"open({str(marker)!r},'w').write(' '.join(sys.argv[1:]))\ntime.sleep(60)")
    stop, lines = threading.Event(), []
    thread, result = start(tmp_path, cli, stop, lines)
    assert until(lambda: any(URL in line for line in lines)) and until(marker.exists)
    assert t.read_state(tmp_path)["phase"] == "open"
    stop.set()
    thread.join(15)
    assert result == [0] and marker.read_text() == "funnel 8765"
    assert t.read_state(tmp_path)["phase"] == "off"


def test_approval_link_goes_to_wizard_state(tmp_path):
    link = "https://login.tailscale.com/f/funnel?node=n1"
    cli = fake_tailscale(tmp_path, f"print('Funnel is not enabled on your tailnet.\\nTo enable, visit:\\n\\n  {link}', flush=True)\ntime.sleep(60)")
    stop, lines = threading.Event(), []
    thread, _ = start(tmp_path, cli, stop, lines, open_fn=lambda url: False)
    assert until(lambda: t.read_state(tmp_path).get("approve") == link)
    assert not any(link in line for line in lines), "посилання — у майстер, не в журнал"
    stop.set()
    thread.join(15)


def test_waits_for_api_before_opening_anything(tmp_path):
    marker = tmp_path / "started"
    cli = fake_tailscale(tmp_path, f"open({str(marker)!r},'w')\ntime.sleep(60)")
    stop, lines = threading.Event(), []
    thread, result = start(tmp_path, cli, stop, lines, reachable=lambda: False)
    time.sleep(0.4)
    stop.set()
    thread.join(5)
    assert result == [0] and not marker.exists() and lines == ["Чекаю API на 127.0.0.1:8765"]


def test_exit_is_a_failure_for_restart(tmp_path):
    thread, result = start(tmp_path, fake_tailscale(tmp_path, "sys.exit(7)"), threading.Event(), [], open_fn=lambda url: False)
    thread.join(10)
    assert result == [1] and t.read_state(tmp_path)["phase"] == "failed"


def test_wizard_step_follows_flag_and_state(tmp_path, monkeypatch):
    from server.setup_status import miniapp_step
    monkeypatch.setattr(t, "cli", lambda: "/bin/true")
    closed = dict(url_fn=lambda: URL, open_fn=lambda url: False)
    assert miniapp_step(tmp_path, **closed)["summary"].startswith("Вимкнено")
    t.enabled_flag(tmp_path).parent.mkdir(parents=True)
    t.enabled_flag(tmp_path).touch()
    t.write_state(tmp_path, phase="approve", url=URL, approve="https://login.tailscale.com/f/funnel?node=n1")
    assert miniapp_step(tmp_path, **closed)["details"]["approve"].startswith("https://login.tailscale.com/")
    done = miniapp_step(tmp_path, url_fn=lambda: URL, open_fn=lambda url: True)
    assert done["state"] == "done" and done["details"]["url"] == URL


def test_unit_starts_only_with_the_wizard_flag():
    unit = (Path(radio345.ROOT) / "deploy/hub/radio345-tunnel.service").read_text(encoding="utf-8")
    assert "ExecCondition=/usr/bin/test -f @ROOT@/.local-data/node/miniapp-on" in unit


def test_plain_up_never_opens_the_tunnel():
    for name in profiles.names():
        assert "tunnel" not in radio345.selected(radio345.load_profile(name)), name
    assert radio345.selected(radio345.load_profile("mac-dev"), ["api", "tunnel"]) == ["api", "tunnel"]


def test_bot_links_carry_this_device_address(monkeypatch):
    from shared import telegram_common as tc
    monkeypatch.setattr(tc, "public_api_url", lambda ttl_s=300: URL)
    assert tc.miniapp_url(fix_id="db:1") == tc.MINIAPP_URL + "?api=https%3A%2F%2Fbox.example-net.ts.net&fix_id=db%3A1"
    calls = []

    class Bot(tc.TelegramBase):
        def _request(self, method, operation, **kwargs):
            calls.append(json.dumps(kwargs["json"]))
            return type("R", (), {"status_code": 200})()

    bot = Bot("1:x", 16000, ":memory:", None)
    bot.sync_menu_button()
    bot.sync_menu_button()
    assert len(calls) == 1 and "box.example-net.ts.net" in calls[0], "кнопка меню — один запит, доки адреса та сама"
