"""Користувачі: перелік і зміна ролі, доступу, імені й режиму сповіщень."""
import re
import subprocess

from shared.android_enrollment import linked_users
from shared.radio_access import configured_listener_logins
from shared.sqlite_connection import get_db
from shared.user_store import (_require_permission, _valid_id,
                               ensure_tailscale_listener_table, tailscale_listener_rows)
from server.user_profiles import ensure_table as ensure_profiles, clean_name
from shared.user_notify_store import ensure_table as ensure_notify, effective_mode, allowed_modes
from shared.management.common import ManagementConflict
from shared.management.common import version


def list_users(db_path, actor_id):
    with get_db(db_path) as db:
        _require_permission(db, actor_id, "users.manage")
        ensure_profiles(db)
        ensure_notify(db)
        rows = db.execute("""SELECT u.user_id, u.role, u.enabled, COALESCE(p.display_name,''),
            COALESCE(p.telegram_name,''), COALESCE(p.username,''), s.notify_mode FROM telegram_users u
            LEFT JOIN telegram_user_profiles p ON p.user_id=u.user_id
            LEFT JOIN telegram_user_settings s ON s.user_id=u.user_id ORDER BY u.user_id""").fetchall()
        android = linked_users(db)
    return {"items": [{"user_id": str(uid), "role": role, "enabled": bool(enabled),
                       "android_connected": uid in android,
                       "display_name": custom, "telegram_name": name, "username": username,
                       "name": custom or name or ("@" + username if username else f"Telegram {uid}"),
                       "notify_mode": effective_mode(role, mode),
                       "version": version((uid, role, enabled, custom, mode))}
                      for uid, role, enabled, custom, name, username, mode in rows]}


def write_user(db_path, actor_id, user_id, role, enabled, expected_version, display_name=None, notify_mode=None):
    _valid_id(user_id)
    if role not in ("admin", "editor", "viewer"):
        raise ValueError("Невідома роль")
    if display_name is not None:
        display_name = clean_name(display_name)
    if notify_mode is not None and notify_mode not in allowed_modes(role):
        raise ValueError("Цей режим сповіщень недоступний для вибраної ролі")
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_permission(db, actor_id, "users.manage")
        ensure_profiles(db)
        ensure_notify(db)
        row = db.execute("SELECT user_id, role, enabled FROM telegram_users WHERE user_id = ?",
                         (user_id,)).fetchone()
        profile = db.execute("SELECT display_name FROM telegram_user_profiles WHERE user_id=?", (user_id,)).fetchone()
        mode_row = db.execute("SELECT notify_mode FROM telegram_user_settings WHERE user_id=?", (user_id,)).fetchone()
        stored_mode = mode_row[0] if mode_row else None
        if (version((*row, profile[0] if profile else "", stored_mode)) if row else None) != expected_version:
            raise ManagementConflict("Користувач змінився. Онови список.")
        if row and row[1:] == ("admin", 1) and (role != "admin" or not enabled):
            admins = db.execute("SELECT COUNT(*) FROM telegram_users WHERE role='admin' AND enabled=1").fetchone()[0]
            if admins <= 1:
                raise ValueError("Не можна вимкнути або понизити останнього адміністратора")
        db.execute("""
            INSERT INTO telegram_users (user_id, role, enabled) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET role=excluded.role, enabled=excluded.enabled
        """, (user_id, role, int(enabled)))
        if notify_mode is not None:
            db.execute("""INSERT INTO telegram_user_settings VALUES (?,?)
                ON CONFLICT(user_id) DO UPDATE SET notify_mode=excluded.notify_mode""", (user_id, notify_mode))
        if display_name is not None:
            db.execute("""INSERT INTO telegram_user_profiles (user_id,display_name) VALUES (?,?)
                ON CONFLICT(user_id) DO UPDATE SET display_name=excluded.display_name""", (user_id, display_name))
    return {"saved": True}


_TAILSCALE_ID = re.compile(r"[1-9][0-9]{0,19}")


def _tailnet_profiles():
    from shared.radio_stream import _tailscale_status

    try:
        status = _tailscale_status()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if status.get("BackendState") != "Running":
        return None
    owner = str((status.get("Self") or {}).get("UserID"))
    return {
        uid: (profile["LoginName"], profile.get("DisplayName") or "", uid == owner)
        for uid, profile in (status.get("User") or {}).items()
        if _TAILSCALE_ID.fullmatch(uid) and profile.get("LoginName")
    }


def list_tailscale_users(db_path, actor_id):
    with get_db(db_path) as db:
        _require_permission(db, actor_id, "users.manage")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tailscale_user_links'").fetchone():
            links = {uid: (login, name, target) for uid, login, name, target in db.execute(
                "SELECT tailscale_id, login, name, user_id FROM tailscale_user_links"
            )}
        else:
            links = {}
        listeners = tailscale_listener_rows(db)
    profiles = _tailnet_profiles()
    visible = profiles or {}
    identities = {**{uid: row[:2] for uid, row in links.items()},
                  **{uid: row[:2] for uid, row in listeners.items()},
                  **{uid: row[:2] for uid, row in visible.items()}}
    legacy = configured_listener_logins()
    items = []
    for uid, (login, name) in sorted(identities.items(), key=lambda item: item[1][0].casefold()):
        linked = links.get(uid)
        target = linked[2] if linked else None
        listener = listeners.get(uid)
        owner = uid in visible and visible[uid][2]
        items.append({"tailscale_id": uid, "login": login, "name": name, "visible": uid in visible,
                      "user_id": str(target) if target is not None else None,
                      "version": version((uid, *linked)) if linked else None,
                      "owner": owner, "listen": owner or (listener[2] if listener else login in legacy),
                      "listen_version": version((uid, *listener)) if listener else None})
    return {"available": profiles is not None, "items": items}


def write_tailscale_link(db_path, actor_id, tailscale_id, user_id, expected_version):
    if not _TAILSCALE_ID.fullmatch(tailscale_id):
        raise ValueError("Некоректний ID Tailscale")
    if user_id is not None:
        _valid_id(user_id)
    profile = None
    if user_id is not None and expected_version is None:
        with get_db(db_path) as db:
            _require_permission(db, actor_id, "users.manage")
        profile = (_tailnet_profiles() or {}).get(tailscale_id)
        if profile is None:
            raise ManagementConflict("Користувача зараз не видно в Tailscale. Онови список.")

    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_permission(db, actor_id, "users.manage")
        db.execute("""CREATE TABLE IF NOT EXISTS tailscale_user_links (
            tailscale_id TEXT PRIMARY KEY, login TEXT NOT NULL, name TEXT NOT NULL,
            user_id INTEGER NOT NULL REFERENCES telegram_users(user_id)
        )""")
        current = db.execute("SELECT login, name, user_id FROM tailscale_user_links WHERE tailscale_id=?",
                             (tailscale_id,)).fetchone()
        if (version((tailscale_id, *current)) if current else None) != expected_version:
            raise ManagementConflict("Зв’язок змінився. Онови список.")
        if user_id is None:
            db.execute("DELETE FROM tailscale_user_links WHERE tailscale_id=?", (tailscale_id,))
        else:
            if not db.execute("SELECT 1 FROM telegram_users WHERE user_id=?", (user_id,)).fetchone():
                raise ValueError("Користувача Radio 345 не знайдено")
            login, name = profile[:2] if profile is not None else current[:2]
            db.execute("""INSERT INTO tailscale_user_links (tailscale_id, login, name, user_id) VALUES (?, ?, ?, ?)
                ON CONFLICT(tailscale_id) DO UPDATE SET user_id=excluded.user_id""",
                       (tailscale_id, login, name, user_id))
    return {"saved": True}


def write_tailscale_listener(db_path, actor_id, tailscale_id, enabled, expected_version):
    if not _TAILSCALE_ID.fullmatch(tailscale_id):
        raise ValueError("Некоректний ID Tailscale")
    with get_db(db_path) as db:
        _require_permission(db, actor_id, "users.manage")
    profile = (_tailnet_profiles() or {}).get(tailscale_id)
    if profile and profile[2]:
        raise ValueError("Власник уже має доступ до ефіру")
    if enabled and not profile:
        raise ManagementConflict("Користувача зараз не видно в Tailscale. Онови список.")

    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_permission(db, actor_id, "users.manage")
        ensure_tailscale_listener_table(db)
        current = tailscale_listener_rows(db).get(tailscale_id)
        if (version((tailscale_id, *current)) if current else None) != expected_version:
            raise ManagementConflict("Доступ до ефіру змінився. Онови список.")
        if not (profile or current):
            raise ManagementConflict("Користувача зараз не видно в Tailscale. Онови список.")
        login, name = (profile or current)[:2]
        db.execute("""INSERT INTO tailscale_listener_access VALUES (?, ?, ?, ?)
            ON CONFLICT(tailscale_id) DO UPDATE SET login=excluded.login, name=excluded.name, enabled=excluded.enabled
        """, (tailscale_id, login, name, int(enabled)))
    return {"listen": enabled, "listen_version": version((tailscale_id, login, name, enabled))}
