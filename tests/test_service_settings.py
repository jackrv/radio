"""Параметри служб (архів, коди доби, телефони, Mini App) — у базі з панелі, .env важливіший."""
from types import SimpleNamespace

import pytest

from shared.event_store import init_db
from shared.runtime_settings import apply_stored, read_runtime_settings, validate, write_runtime_settings


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "events.db"
    init_db(path)
    return path


def test_ngrok_domain_is_normalized_or_rejected():
    assert validate({"RADIO345_NGROK_URL": "https://Example-1.ngrok.app/"}) == {"RADIO345_NGROK_URL": "https://example-1.ngrok.app"}
    assert validate({"RADIO345_NGROK_URL": ""}) == {"RADIO345_NGROK_URL": ""}
    for bad in ("http://example.ngrok.app", "https://example.ngrok.app/path", "https://u:p@example.ngrok.app",
                "https://example.ngrok.app:8443", "https://localhost"):
        with pytest.raises(ValueError):
            validate({"RADIO345_NGROK_URL": bad})


@pytest.mark.parametrize("values", [{"RECORDINGS_RETENTION_DAYS": 0}, {"RECORDINGS_MAX_GB": 0.1},
                                    {"DAILY_CODES_CHANGE_HOUR": 24}, {"RADIO_STREAM_MODE": "loud"}])
def test_out_of_range_values_are_refused(values):
    with pytest.raises(ValueError):
        validate(values)


def test_saved_values_reach_config_with_bytes_from_gigabytes(db, monkeypatch):
    monkeypatch.delenv("RADIO_STREAM_MODE", raising=False)
    write_runtime_settings(db, {"RECORDINGS_RETENTION_DAYS": 30, "RECORDINGS_MAX_GB": 1.5,
                                "DAILY_CODES_CHANGE_HOUR": 18, "RADIO_STREAM_MODE": "all"}, 0)
    target = SimpleNamespace()
    assert apply_stored(db, target)
    assert (target.RECORDINGS_RETENTION_DAYS, target.DAILY_CODES_CHANGE_HOUR, target.RADIO_STREAM_MODE) == (30, 18, "all")
    assert target.RECORDINGS_MAX_BYTES == int(1.5 * 1024 ** 3)


def test_env_is_moved_once_and_never_overwrites_the_panel(db, tmp_path, monkeypatch):
    from shared import bot_settings
    from shared.env_migration import in_database, migrate
    token = "123456789:" + "A" * 35
    (tmp_path / ".env").write_text(f"TELEGRAM_BOT_TOKEN={token}\nRADIO345_NGROK_URL=https://Old.ngrok.app\n"
                                   "RADIO_STREAM_MODE=watch\nOTHER=1\n")
    assert migrate(tmp_path, db) == ["TELEGRAM_BOT_TOKEN", "RADIO345_NGROK_URL"], "типовий режим не переносимо"
    assert bot_settings.stored_token(db) == token
    assert read_runtime_settings(db)["values"]["RADIO345_NGROK_URL"] == "https://old.ngrok.app"
    assert in_database(db) == {"TELEGRAM_BOT_TOKEN", "RADIO345_NGROK_URL"}
    revision = read_runtime_settings(db)["revision"]
    write_runtime_settings(db, {"RADIO345_NGROK_URL": "https://new.ngrok.app"}, revision)
    assert migrate(tmp_path, db) == []
    assert read_runtime_settings(db)["values"]["RADIO345_NGROK_URL"] == "https://new.ngrok.app"


def test_bad_env_value_is_skipped(db, tmp_path):
    from shared.env_migration import migrate
    (tmp_path / ".env").write_text("RADIO345_NGROK_URL=http://plain.example\nRADIO_STREAM_MODE=loud\n")
    assert migrate(tmp_path, db) == []


def test_broken_database_keeps_config_values(tmp_path):
    target = SimpleNamespace(RECORDINGS_RETENTION_DAYS=7)
    assert apply_stored(tmp_path / "missing" / "events.db", target) is False
    assert target.RECORDINGS_RETENTION_DAYS == 7


def test_tunnel_takes_domain_from_the_panel_only(db, monkeypatch):
    import config
    from server import miniapp_tunnel
    monkeypatch.setattr(config, "DB_PATH", str(db))
    monkeypatch.setenv("RADIO345_NGROK_URL", "https://env.ngrok.app")
    assert miniapp_tunnel.configured_url() == ""
    write_runtime_settings(db, {"RADIO345_NGROK_URL": "https://saved.ngrok.app"}, 0)
    assert miniapp_tunnel.configured_url() == "https://saved.ngrok.app"


def test_tunnel_check_names_what_is_missing(db, monkeypatch, tmp_path):
    import config
    from server import miniapp_tunnel
    monkeypatch.setattr(config, "DB_PATH", str(db))
    monkeypatch.setattr(miniapp_tunnel, "ROOT", tmp_path)
    monkeypatch.delenv("RADIO345_NGROK_URL", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="токен бота, домен ngrok"):
        miniapp_tunnel.main(["--check"])


def test_panel_saves_and_applies_in_its_own_process(db, tmp_path, monkeypatch):
    import config
    from fastapi.testclient import TestClient
    from server.api.local_dashboard import create_dashboard
    from shared.user_store import bootstrap_admin, init_users_db
    from tests.test_live_config import KEY, ORIGIN
    for key in ("RECORDINGS_RETENTION_DAYS", "RECORDINGS_MAX_GB", "RECORDINGS_MAX_BYTES", "DAILY_CODES_CHANGE_HOUR"):
        monkeypatch.setattr(config, key, getattr(config, key))   # повернути після тесту
    init_users_db(db)
    bootstrap_admin(db, 1001)
    app = create_dashboard(db, KEY, diagnostics_path=tmp_path / "d.json", recordings_dir=tmp_path / "r")
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 1)) as client:
        client.post("/session", json={"token": KEY}, headers={"Origin": ORIGIN})
        state = client.get("/api/runtime-settings").json()
        body = {"values": {"RECORDINGS_RETENTION_DAYS": 21, "RECORDINGS_MAX_GB": 2, "DAILY_CODES_CHANGE_HOUR": 18},
                "expected_revision": state["revision"]}
        assert client.put("/api/runtime-settings", json=body, headers={"Origin": ORIGIN}).status_code == 200
        assert client.get("/api/runtime-settings").json()["values"]["RECORDINGS_MAX_GB"] == 2
        assert client.get("/api/daily-codes").json()["change_hour"] == 18, "година кодів — без перезапуску панелі"
    assert config.RECORDINGS_MAX_BYTES == 2 * 1024 ** 3


def test_panel_never_sees_or_wipes_the_android_secret(db, tmp_path):
    from fastapi.testclient import TestClient
    from server.api.local_dashboard import create_dashboard
    from shared.user_store import bootstrap_admin, init_users_db
    from tests.test_live_config import KEY, ORIGIN
    init_users_db(db)
    bootstrap_admin(db, 1001)
    write_runtime_settings(db, {"RADIO345_ANDROID_OAUTH_SECRET": "synthetic-secret"}, 0)
    app = create_dashboard(db, KEY, diagnostics_path=tmp_path / "d.json", recordings_dir=tmp_path / "r")
    with TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 1)) as client:
        client.post("/session", json={"token": KEY}, headers={"Origin": ORIGIN})
        state = client.get("/api/runtime-settings").json()
        assert state["values"]["RADIO345_ANDROID_OAUTH_SECRET"] == "задано"
        assert "synthetic-secret" not in client.get("/api/runtime-settings").text
        body = {"values": {**state["values"], "COOLDOWN_S": 5}, "expected_revision": state["revision"]}
        saved = client.put("/api/runtime-settings", json=body, headers={"Origin": ORIGIN})
        assert saved.status_code == 200 and "synthetic-secret" not in saved.text
    assert read_runtime_settings(db)["values"]["RADIO345_ANDROID_OAUTH_SECRET"] == "synthetic-secret"


def test_ptt_and_fingerprint_are_checked():
    assert validate({"RADIO_PTT": "gpio!:gpiochip0:17"}) == {"RADIO_PTT": "gpio!:gpiochip0:17"}
    fp = ":".join(["ab"] * 32)
    assert validate({"RADIO345_ANDROID_CERT_SHA256": fp}) == {"RADIO345_ANDROID_CERT_SHA256": fp.upper()}
    for bad in ({"RADIO_PTT": "rm -rf"}, {"RADIO345_ANDROID_CERT_SHA256": "AB:CD"}):
        with pytest.raises(ValueError):
            validate(bad)
