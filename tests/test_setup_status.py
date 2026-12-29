import sqlite3
import subprocess
from contextlib import closing

from server import setup_status as s
from tests.test_miniapp_management import setup  # noqa: F401  (фікстура тимчасової бази)


def completed(stdout="", code=0):
    return subprocess.CompletedProcess([], code, stdout=stdout, stderr="")


def make_db(path, entries=0, events=0):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE dictionary_entries (id INTEGER PRIMARY KEY, name TEXT)")
        db.execute("CREATE TABLE radio_events (id INTEGER PRIMARY KEY)")
        db.executemany("INSERT INTO dictionary_entries (name) VALUES (?)", [(f"Тест{i}",) for i in range(entries)])
        db.executemany("INSERT INTO radio_events DEFAULT VALUES", [()] * events)
        db.commit()


def test_wifi_connected_and_access_point(monkeypatch):
    monkeypatch.setattr(s.sys, "platform", "linux")
    monkeypatch.setattr(s.shutil, "which", lambda name: "/usr/bin/nmcli")
    online = s.wifi_step(lambda *a, **k: completed("wifi:connected:ТестМережа\nloopback:connected (externally):lo\n"))
    assert online["state"] == s.DONE and online["details"]["connection"] == "ТестМережа"
    imager = lambda args, **k: completed("Дім\n" if "-g" in args else "wifi:connected:netplan-wlan0-Дім\n")
    assert s.wifi_step(imager)["summary"] == "Під'єднано: Wi-Fi «Дім»"
    ap = s.wifi_step(lambda *a, **k: completed("wifi:connected:radio345-setup\n"))
    assert ap["state"] == s.TODO
    assert s.wifi_step(lambda *a, **k: completed("", 1))["state"] == s.UNKNOWN


def test_wifi_skipped_off_linux(monkeypatch):
    monkeypatch.setattr(s.sys, "platform", "darwin")
    assert s.wifi_step()["state"] == s.SKIP


def test_tailscale_states():
    running = {"BackendState": "Running", "Self": {"DNSName": "test-pi.example.ts.net.", "TailscaleIPs": ["100.64.0.1"]}}
    done = s.tailscale_step(lambda: running)
    assert done["state"] == s.DONE and done["details"]["name"] == "test-pi.example.ts.net"
    assert s.tailscale_step(lambda: {"BackendState": "NeedsLogin"})["summary"].startswith("Потрібен вхід")
    assert s.tailscale_step(lambda: {})["state"] == s.TODO


def test_update_needs_git(tmp_path):
    assert s.update_step(tmp_path)["state"] == s.TODO
    (tmp_path / ".git").mkdir()
    done = s.update_step(tmp_path, lambda *a, **k: completed("abc1234\n"))
    assert done["state"] == s.DONE and done["details"]["commit"] == "abc1234"


def test_database_states(tmp_path):
    db = tmp_path / "events.db"
    assert s.database_step(db)["state"] == s.TODO
    make_db(db, entries=0, events=3)
    assert s.database_step(db)["state"] == s.TODO
    make_db(tmp_path / "full.db", entries=2, events=5)
    full = s.database_step(tmp_path / "full.db")
    assert full["state"] == s.DONE and full["details"] == {"entries": 2, "events": 5}


def test_telegram_needs_token_and_admin(tmp_path, monkeypatch):
    import shared.user_store as ds
    monkeypatch.setattr(ds, "has_active_admin", lambda path: False)
    assert s.telegram_step(tmp_path / "x.db", "")["summary"] == "Бота ще не під'єднано"
    assert "адміністратора ще немає" in s.telegram_step(tmp_path / "x.db", "123:abc")["summary"]
    monkeypatch.setattr(ds, "has_active_admin", lambda path: True)
    assert s.telegram_step(tmp_path / "x.db", "123:abc")["state"] == s.DONE


def test_stock_model_is_a_valid_choice(tmp_path):
    assert s.model_step(tmp_path)["state"] == s.TODO
    (tmp_path / "model.bin").write_bytes(b"x")
    (tmp_path / "VERSION").write_text("stock\n", encoding="utf-8")
    stock = s.model_step(tmp_path)
    assert stock["state"] == s.DONE and stock["details"]["version"] == "stock"


def test_sound_step():
    choice = lambda root: {"values": {"RADIO_INPUT_DEVICE": "USB"}}
    done = s.sound_step("/x", choice, lambda device: {"card": 2, "controls": [], "error": None})
    assert done["state"] == s.DONE and done["summary"] == "Вхід: USB · карта 2"
    empty = s.sound_step("/x", lambda root: {"values": {"RADIO_INPUT_DEVICE": ""}}, None)
    assert empty["state"] == s.TODO
    absent = s.sound_step("/x", choice, lambda device: {"card": None, "controls": [], "error": None, "missing": True})
    assert absent["state"] == s.TODO and "не видно" in absent["summary"]
    broken = s.sound_step("/x", choice, lambda device: {"card": 2, "controls": [], "error": "Мікшер недоступний"})
    assert broken["state"] == s.UNKNOWN


def test_collect_survives_failing_step(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "sound_step", lambda root: 1 / 0)
    db = tmp_path / "events.db"
    make_db(db, entries=1)
    result = s.collect(tmp_path, db, "", tailscale=lambda: {})
    assert [x["state"] for x in result["steps"]][-1] == s.UNKNOWN
    assert result["ready"] is False


def test_setup_endpoint_requires_session_and_reports_steps(setup, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from server.api.local_dashboard import create_dashboard
    import shared.radio_stream as rs
    monkeypatch.setattr(rs, "_tailscale_status", lambda: {})
    origin, key = "http://127.0.0.1:8766", "x" * 43
    _, path = setup
    app = create_dashboard(path, key, diagnostics_path=tmp_path / "d.json", recordings_dir=tmp_path / "r")
    with TestClient(app, base_url=origin, client=("127.0.0.1", 12345)) as client:
        assert client.get("/api/setup").status_code in (401, 403)
        assert client.post("/session", json={"token": key}, headers={"Origin": origin}).status_code == 204
        body = client.get("/api/setup").json()
    assert [x["id"] for x in body["steps"]] == ["wifi", "tailscale", "update", "database", "model", "telegram", "miniapp", "sound"]
    assert "sources" not in body


def test_fresh_pi_panel_works_before_first_admin(tmp_path):
    """Панель — власник: не залежить від адміністратора Telegram (його створює майстер у цій самій панелі)."""
    from fastapi.testclient import TestClient
    from server.api.local_dashboard import create_dashboard
    from shared.sqlite_connection import get_db
    from shared.user_store import init_users_db
    db, origin, key = tmp_path / "events.db", "http://127.0.0.1:8766", "x" * 43
    app = create_dashboard(db, key, diagnostics_path=tmp_path / "d.json", recordings_dir=tmp_path / "r")
    with TestClient(app, base_url=origin, client=("127.0.0.1", 1)) as client:
        assert client.post("/session", json={"token": key}, headers={"Origin": origin}).status_code == 204
        assert client.get("/api/setup").status_code == 200, "таблиці користувачів ще немає"
        init_users_db(db)
        assert client.get("/preview/admin/api/notifications/mode").status_code == 409, "перегляд Mini App — лише з адміністратором Telegram"
        assert client.get("/api/setup").status_code == 200, "адміністратора ще немає"
        from shared.dictionary_store import init_db as init_dictionaries
        init_dictionaries(db)
        version = client.get("/api/dictionaries").json()["callsigns"]["version"]
        saved = client.put("/api/dictionaries/callsigns", json={"entries": [{"raw_line": "вишня: 68", "enabled": True}],
                                                                "expected_version": version}, headers={"Origin": origin})
        assert saved.status_code == 200, saved.text   # перший позивний — до адміністратора Telegram
        with get_db(db) as conn:
            conn.execute("INSERT INTO telegram_users (user_id, role, enabled) VALUES (1, 'admin', 0)")
        assert client.get("/api/setup").status_code == 200, "ролі Telegram панелі не стосуються"


def test_mini_app_is_optional(tmp_path, monkeypatch):
    names = ("wifi", "tailscale", "update", "database", "model", "telegram", "sound")
    for name in names:
        monkeypatch.setattr(s, f"{name}_step", lambda *a, _n=name, **k: s.step(_n, _n, s.DONE, ""))
    monkeypatch.setattr(s, "miniapp_step", lambda root: s.step("miniapp", "Mini App", s.TODO, "Вимкнено"))
    result = s.collect(tmp_path, tmp_path / "x.db", "")
    assert result["ready"] is True and [x["id"] for x in result["steps"] if x["optional"]] == ["miniapp"]
    monkeypatch.setattr(s, "sound_step", lambda root: s.step("sound", "Звук", s.TODO, ""))
    assert s.collect(tmp_path, tmp_path / "x.db", "")["ready"] is False
