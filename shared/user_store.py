"""Пользователи Telegram Mini App и серверные права доступа."""

from contextlib import closing
from pathlib import Path
import sqlite3

from shared.sqlite_connection import get_db, read_only

PERMISSIONS = {
    "viewer": frozenset({
        "status.read",
    }),
    "editor": frozenset({
        "status.read", "events.read", "dictionaries.read",
        "corrections.write", "dictionaries.write",
    }),
    "admin": frozenset({
        "status.read", "events.read", "dictionaries.read",
        "corrections.write", "dictionaries.write",
        "settings.read", "settings.write",
        "audio.control", "users.manage",
    }),
}


# Власник локальної панелі: повні права, без запису в telegram_users (панель перевіряє власника сама:
# Tailscale, ключ, сесія). Telegram-ідентифікатори завжди > 0, тож бот і Mini App цим id не скористаються.
LOCAL_OWNER = 0


def _valid_id(user_id):
    if type(user_id) is not int or not (0 < user_id < 2**63):
        raise ValueError("Некоректний Telegram user_id")
    return user_id


def init_users_db(db_path):
    with get_db(db_path) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS telegram_users (
                user_id INTEGER PRIMARY KEY,
                role TEXT NOT NULL
                    CHECK (role IN ('admin','editor','viewer')),
                enabled INTEGER NOT NULL DEFAULT 1
                    CHECK (enabled IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        ensure_archived_users(db)


def ensure_archived_users(db):
    db.execute("""CREATE TABLE IF NOT EXISTS archived_users (
        user_id INTEGER PRIMARY KEY REFERENCES telegram_users(user_id)
    )""")


def user_archived(db, user_id):
    return db.execute("SELECT 1 FROM archived_users WHERE user_id=?", (user_id,)).fetchone() is not None


def ensure_tailscale_listener_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS tailscale_listener_access (
        tailscale_id TEXT PRIMARY KEY, login TEXT NOT NULL, name TEXT NOT NULL,
        enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
    )""")


def tailscale_listener_rows(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tailscale_listener_access'").fetchone():
        return {}
    return {uid: (login, name, bool(enabled)) for uid, login, name, enabled in db.execute(
        "SELECT tailscale_id, login, name, enabled FROM tailscale_listener_access"
    )}


def read_tailscale_listener_overrides(db_path):
    with closing(read_only(db_path)) as db:
        return {uid: row[2] for uid, row in tailscale_listener_rows(db).items()}


def bootstrap_admin(db_path, user_id):
    """Однократная локальная инициализация. Не вызывать через API."""
    _valid_id(user_id)

    with get_db(db_path) as db:
        current = db.execute(
            "SELECT role, enabled FROM telegram_users WHERE user_id = ?",
            (user_id,),
        ).fetchone()

        if current == ("admin", 1):
            return False

        if db.execute(
            "SELECT 1 FROM telegram_users LIMIT 1"
        ).fetchone():
            raise RuntimeError(
                "Користувачі вже є: bootstrap заборонено"
            )

        db.execute(
            "INSERT INTO telegram_users (user_id,role) "
            "VALUES (?,'admin')",
            (user_id,),
        )

        return True


def _require_permission(db, user_id, permission):
    if permission not in PERMISSIONS["admin"]:
        raise ValueError("Невідомий дозвіл")
    if user_id == LOCAL_OWNER and type(user_id) is int:
        return "admin"
    _valid_id(user_id)

    row = db.execute(
        "SELECT role, enabled FROM telegram_users WHERE user_id = ?",
        (user_id,),
    ).fetchone()

    if (
        row is None
        or row[1] != 1
        or permission not in PERMISSIONS[row[0]]
    ):
        raise PermissionError("Доступ заборонено")

    return row[0]


def require_permission(db_path, user_id, permission):
    with get_db(db_path) as db:
        return _require_permission(db, user_id, permission)


def create_user(db_path, actor_id, user_id, *, role="viewer"):
    """Добавление пользователя только администратором."""
    _valid_id(user_id)

    if role not in ("viewer", "editor"):
        raise ValueError("Роль неприпустима для створення")

    with get_db(db_path) as db:
        _require_permission(db, actor_id, "users.manage")

        db.execute(
            "INSERT INTO telegram_users (user_id,role) "
            "VALUES (?,?)",
            (user_id, role),
        )


def has_active_admin(db_path) -> bool:
    """Чи є активний адміністратор Mini App (лише читання; немає бази чи таблиці — ні)."""
    path = Path(db_path).resolve()
    if not path.is_file():
        return False
    try:
        with closing(read_only(path)) as db:
            row = db.execute("SELECT COUNT(*) FROM telegram_users WHERE role='admin' AND enabled=1").fetchone()
    except sqlite3.Error:
        return False
    return bool(row and row[0])
