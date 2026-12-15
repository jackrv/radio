import io
import json
import urllib.error

import pytest
from fastapi import HTTPException

from shared import bot_settings as b
from shared.user_store import init_users_db
from server.api.panel import setup as panel_setup

TOKEN = "123456789:" + "A" * 35


def test_token_lives_only_in_the_database(tmp_path, monkeypatch):
    db = tmp_path / "events.db"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "9:" + "B" * 35)
    assert b.bot_token(db) == "", "середовище не читається"
    b.save_token(db, TOKEN)
    assert b.bot_token(db) == TOKEN
    with pytest.raises(ValueError):
        b.save_token(db, "not-a-token")


def test_claim_once_only_with_fresh_code_and_without_admin(tmp_path):
    db = tmp_path / "events.db"
    init_users_db(db)
    now = [1000.0]
    code = b.new_claim(db, clock=lambda: now[0])
    assert not b.claim_admin(db, 501, "wrong", clock=lambda: now[0])
    now[0] += b.CLAIM_TTL_S + 1
    assert not b.claim_admin(db, 501, code, clock=lambda: now[0])     # застарів
    code = b.new_claim(db, clock=lambda: now[0])
    assert b.claim_admin(db, 501, code, clock=lambda: now[0])
    assert not b.claim_admin(db, 502, code, clock=lambda: now[0])     # одноразовий
    other = b.new_claim(db, clock=lambda: now[0])
    assert not b.claim_admin(db, 502, other, clock=lambda: now[0])    # адміністратор уже є


def fake_urlopen(payload=None, code=None):
    def urlopen(url, timeout):
        assert url.endswith("/getMe")
        if code:
            raise urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(b"{}"))
        return io.BytesIO(json.dumps(payload).encode())
    return urlopen


def test_get_me_errors_do_not_leak_token():
    assert panel_setup.telegram_get_me(TOKEN, fake_urlopen({"ok": True, "result": {"username": "test_bot", "first_name": "Т"}})) \
        == {"username": "test_bot", "name": "Т"}
    with pytest.raises(HTTPException) as err:
        panel_setup.telegram_get_me(TOKEN, fake_urlopen(code=401))
    assert TOKEN not in err.value.detail and "не прийняв" in err.value.detail


def test_bot_start_with_code_makes_first_admin(tmp_path, monkeypatch):
    from server.telegram_access import AccessMixin
    from server.management import users
    monkeypatch.setattr(users, "_tailnet_profiles", lambda: {
        "9007199254740991": ("owner@example.invalid", "Синтетичний власник", True),
        "9007199254740992": ("guest@example.invalid", "Синтетичний гість", False)})
    db = tmp_path / "events.db"
    init_users_db(db)
    code = b.new_claim(db)
    sent = []

    class Bot(AccessMixin):
        db_path = db
        log = __import__("logging").getLogger("test")
        def send_status(self, text, **kw): sent.append(text); return True
        def clean_command(self, msg): pass
        def _access_markup(self, user_id): return None

    msg = {"text": f"/start {code}", "chat": {"id": 777, "type": "private"}, "from": {"id": 777, "first_name": "Тест"}}
    assert Bot()._handle_start(msg)
    assert "адміністратор" in sent[-1]
    from shared.user_store import has_active_admin
    assert has_active_admin(db)
    from shared.sqlite_connection import get_db
    with get_db(db) as conn:
        links = conn.execute("SELECT tailscale_id, user_id FROM tailscale_user_links").fetchall()
    conn.close()
    assert links == [("9007199254740991", 777)], "власник Pi сам зв’язаний з першим адміністратором"
    assert not users.link_tailnet_owner(db, 778), "наявний зв’язок не перезаписується"
