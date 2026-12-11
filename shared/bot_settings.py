"""Токен бота й перший адміністратор — у базі, без ручного .env (майстер «Telegram»).

Токен: змінна середовища TELEGRAM_BOT_TOKEN важливіша, якщо задана (навіть порожня: так r345 вимикає
бота в профілях без нього); інакше — значення з бази. Перший адміністратор: майстер видає одноразовий
код, бот робить адміністратором лише того, хто прийшов із /start <код>, поки адміністратора немає.
"""
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from shared.sqlite_connection import get_db

TOKEN_KEY = "telegram_bot_token"
CLAIM_KEY = "telegram_admin_claim"
CLAIM_TTL_S = 15 * 60
TOKEN_RE = re.compile(r"^\d{5,15}:[A-Za-z0-9_-]{30,64}$")


def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL)""")


def _get(db_path, key):
    try:
        if not Path(db_path).is_file():
            return None
        with closing(sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)) as db:
            row = db.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def valid_token(token: str) -> bool:
    return bool(TOKEN_RE.match(token or ""))


def bot_token(db_path, env=None) -> str:
    env = os.environ if env is None else env
    if "TELEGRAM_BOT_TOKEN" in env:
        return (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    return (_get(db_path, TOKEN_KEY) or "").strip()


def token_source(db_path, env=None) -> str:
    """«env», «база» чи «» — звідки береться токен (для майстра; сам токен не показуємо)."""
    env = os.environ if env is None else env
    if (env.get("TELEGRAM_BOT_TOKEN") or "").strip():
        return "env"
    return "база" if _get(db_path, TOKEN_KEY) else ""


def save_token(db_path, token: str):
    token = (token or "").strip()
    if not valid_token(token):
        raise ValueError("Це не схоже на токен BotFather (число:ключ)")
    with get_db(db_path) as db:
        _ensure(db)
        db.execute("INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                   (TOKEN_KEY, token, time.time()))


def new_claim(db_path, clock=time.time) -> str:
    """Одноразовий код для /start: дійсний CLAIM_TTL_S; новий скасовує попередній."""
    code = secrets.token_urlsafe(12).replace("-", "").replace("_", "")[:16]
    with get_db(db_path) as db:
        _ensure(db)
        db.execute("INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                   "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                   (CLAIM_KEY, code, clock()))
    return code


def claim_admin(db_path, user_id: int, code: str, clock=time.time) -> bool:
    """Зробити адміністратором, якщо код збігся, не застарів і активного адміністратора немає."""
    if type(user_id) is not int or user_id <= 0 or not code:
        return False
    from shared.user_store import init_users_db
    init_users_db(db_path)
    with get_db(db_path) as db:
        _ensure(db)
        row = db.execute("SELECT value, updated_at FROM app_settings WHERE key = ?", (CLAIM_KEY,)).fetchone()
        if not row or not secrets.compare_digest(row[0], code) or clock() - row[1] > CLAIM_TTL_S:
            return False
        if db.execute("SELECT 1 FROM telegram_users WHERE role = 'admin' AND enabled = 1").fetchone():
            return False
        db.execute("INSERT INTO telegram_users (user_id, role, enabled) VALUES (?, 'admin', 1) "
                   "ON CONFLICT(user_id) DO UPDATE SET role = 'admin', enabled = 1", (user_id,))
        db.execute("DELETE FROM app_settings WHERE key = ?", (CLAIM_KEY,))
    return True
