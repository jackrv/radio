"""Одноразове підключення Android до ефіру для схвалених користувачів Telegram."""

import hashlib
import re
import secrets
import time
from contextlib import closing

from shared.radio_access import TAG, TOKEN, android_values
from shared.sqlite_connection import get_db, read_only

LIFETIME = 900
UNCLAIMED = "digest=? AND expires>? AND claimed=0"


def configuration(db_path):
    """Налаштування Android із бази (панель: Налаштування → Пороги → «Android») або None."""
    from shared.runtime_settings import read_runtime_settings
    try:
        return android_values(read_runtime_settings(db_path)["values"])
    except Exception:
        return None


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _ensure_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS android_enrollment (
        user_id INTEGER PRIMARY KEY,
        digest TEXT UNIQUE NOT NULL,
        expires INTEGER NOT NULL,
        claimed INTEGER NOT NULL DEFAULT 0,
        node_id TEXT
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS android_listeners (
        user_id INTEGER PRIMARY KEY,
        node_id TEXT UNIQUE NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS radio_user_devices (
        node_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL
    )""")
    db.execute("INSERT OR IGNORE INTO radio_user_devices SELECT node_id,user_id FROM android_listeners")


def set_listener_access(db, user_id, allowed):
    db.execute("""CREATE TABLE IF NOT EXISTS android_listener_denials (
        user_id INTEGER PRIMARY KEY REFERENCES telegram_users(user_id)
    )""")
    if allowed:
        db.execute("DELETE FROM android_listener_denials WHERE user_id=?", (user_id,))
    else:
        db.execute("INSERT OR IGNORE INTO android_listener_denials VALUES (?)", (user_id,))
        if _has_table(db, "android_enrollment"):
            db.execute("DELETE FROM android_enrollment WHERE user_id=?", (user_id,))


def denied_listeners(db):
    if not _has_table(db, "android_listener_denials"):
        return frozenset()
    return frozenset(row[0] for row in db.execute("SELECT user_id FROM android_listener_denials"))


def _eligible_users(db):
    query = "SELECT user_id FROM telegram_users WHERE enabled=1"
    if _has_table(db, "android_listener_denials"):
        query += " AND user_id NOT IN (SELECT user_id FROM android_listener_denials)"
    return query


def _claimable(db):
    return f"{UNCLAIMED} AND user_id IN ({_eligible_users(db)})"


def issue(db_path, user_id):
    token = secrets.token_urlsafe(32)
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure_tables(db)
        if not db.execute(f"SELECT 1 WHERE ? IN ({_eligible_users(db)})", (user_id,)).fetchone():
            return None
        db.execute("""INSERT INTO android_enrollment(user_id, digest, expires) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE
                SET digest=excluded.digest, expires=excluded.expires, claimed=0, node_id=NULL""",
                   (user_id, _digest(token), int(time.time()) + LIFETIME))
    return token


def can_download(db_path, digest):
    return bool(re.fullmatch(r"[a-f0-9]{64}", digest)) and _unclaimed(db_path, digest)


def _unclaimed(db_path, digest):
    # Невідомі, прострочені та повторні коди не беруть блокування на запис.
    with closing(read_only(db_path)) as db:
        return _has_table(db, "android_enrollment") and bool(db.execute(
            f"SELECT 1 FROM android_enrollment WHERE {_claimable(db)}", (digest, int(time.time()))).fetchone())


def claim(db_path, token):
    if not TOKEN.fullmatch(token):
        return False
    digest = _digest(token)
    if not _unclaimed(db_path, digest):
        return False
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        return db.execute(f"UPDATE android_enrollment SET claimed=1 WHERE {_claimable(db)}",
                          (digest, int(time.time()))).rowcount == 1


def release_failed_claim(db_path, token):
    with get_db(db_path) as db:
        db.execute("UPDATE android_enrollment SET claimed=0 WHERE digest=? AND node_id IS NULL", (_digest(token),))


def bind(db_path, token, node_id):
    if not TOKEN.fullmatch(token) or not node_id:
        return False
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure_tables(db)
        row = db.execute(f"""SELECT user_id, node_id FROM android_enrollment
            WHERE digest=? AND expires>? AND claimed=1 AND user_id IN ({_eligible_users(db)})""",
                         (_digest(token), int(time.time()))).fetchone()
        if row is None:
            return False
        user_id, previous_node = row
        if previous_node is not None:
            return previous_node == node_id
        if db.execute("SELECT 1 FROM radio_user_devices WHERE node_id=? AND user_id<>?",
                      (node_id, user_id)).fetchone():
            return False
        db.execute("INSERT OR IGNORE INTO radio_user_devices(node_id,user_id) VALUES (?,?)", (node_id, user_id))
        db.execute("""INSERT INTO android_listeners(user_id, node_id) VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET node_id=excluded.node_id""", (user_id, node_id))
        db.execute("UPDATE android_enrollment SET node_id=? WHERE user_id=?", (node_id, user_id))
        return True


def active_nodes(db_path):
    with closing(read_only(db_path)) as db:
        if not _has_table(db, "android_listeners"):
            return frozenset()
        table = "radio_user_devices" if _has_table(db, "radio_user_devices") else "android_listeners"
        return frozenset(row[0] for row in db.execute(
            f"SELECT node_id FROM {table} WHERE user_id IN ({_eligible_users(db)})"))


def linked_users(db):
    if not _has_table(db, "android_listeners"):
        return frozenset()
    return frozenset(row[0] for row in db.execute("SELECT user_id FROM android_listeners"))


def _has_table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
