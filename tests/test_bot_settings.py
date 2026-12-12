import io
import json
import urllib.error

import pytest
from fastapi import HTTPException

from shared import bot_settings as b
from shared.user_store import init_users_db
from server.api.panel import setup as panel_setup

TOKEN = "123456789:" + "A" * 35


def test_token_from_database_env_only_until_moved(tmp_path):
    db = tmp_path / "events.db"
    other = "9:" + "B" * 35
    assert b.bot_token(db, {}) == ""
    assert b.bot_token(db, {"TELEGRAM_BOT_TOKEN": other}) == other and b.token_source(db, {"TELEGRAM_BOT_TOKEN": other}) == "env"
    b.save_token(db, TOKEN)
    assert b.bot_token(db, {"TELEGRAM_BOT_TOKEN": other}) == TOKEN, "база важливіша за .env"
    assert b.token_source(db, {}) == "база"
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


def test_bot_start_with_code_makes_first_admin(tmp_path):
    from server.telegram_access import AccessMixin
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
    from server.dictionary_setup import has_active_admin
    assert has_active_admin(db)
