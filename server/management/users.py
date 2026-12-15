"""Користувачі: перелік і зміна ролі, доступу, імені й режиму сповіщень."""
import re
import subprocess

from shared.android_enrollment import denied_listeners, linked_users, set_listener_access
from shared.radio_access import TAG
from shared.sqlite_connection import get_db
from shared.user_store import (_require_permission, _valid_id,
                               ensure_archived_users, ensure_tailscale_listener_table,
                               tailscale_listener_rows, user_archived)
from server.user_profiles import ensure_table as ensure_profiles, clean_name
from shared.user_notify_store import ensure_table as ensure_notify, effective_mode, allowed_modes
from shared.management.common import ManagementConflict
from shared.management.common import version
from shared.user_radio_permissions import device_bindings, transmit_permission, set_transmit_permission

_UNSET = object()


def list_users(db_path, actor_id, *, archived=False):
    with get_db(db_path) as db:
        _require_permission(db, actor_id, "users.manage")
        ensure_profiles(db)
        ensure_notify(db)
        ensure_archived_users(db)
        rows = db.execute("""SELECT u.user_id, u.role, u.enabled, COALESCE(p.display_name,''),
            COALESCE(p.telegram_name,''), COALESCE(p.username,''), s.notify_mode FROM telegram_users u
            LEFT JOIN telegram_user_profiles p ON p.user_id=u.user_id
            LEFT JOIN telegram_user_settings s ON s.user_id=u.user_id
            WHERE EXISTS (SELECT 1 FROM archived_users a WHERE a.user_id=u.user_id) = ?
            ORDER BY u.user_id""", (archived,)).fetchall()
        android = linked_users(db)
        denied = denied_listeners(db)
        radios = {row[0]: transmit_permission(db, row[0]) for row in rows}
        devices = device_bindings(db)
    return {"items": [{"user_id": str(uid), "role": role, "enabled": bool(enabled),
                       "android_connected": uid in android,
                       "android_listen": uid not in denied,
                       "radio_transmit": radios[uid],
                       "devices": [{"id": node, "name": "Android", "platform": "Android"} for node, owner in devices if owner == uid],
                       "display_name": custom, "telegram_name": name, "username": username,
                       "name": custom or name or ("@" + username if username else f"Telegram {uid}"),
                       "notify_mode": effective_mode(role, mode),
                       "version": version((uid, role, enabled, custom, mode, uid not in denied, radios[uid], archived))}
                      for uid, role, enabled, custom, name, username, mode in rows]}


def write_user(db_path, actor_id, user_id, role, enabled, expected_version, display_name=None, notify_mode=None,
               *, android_listen=None, radio_transmit=_UNSET):
    _valid_id(user_id)
    if radio_transmit is not _UNSET and radio_transmit is not None and type(radio_transmit) is not bool:
        raise ValueError("Дозвіл передачі має бути логічним значенням")
    if role not in ("admin", "editor", "viewer"):
        raise ValueError("Невідома роль")
    if display_name is not None:
        display_name = clean_name(display_name)
    if notify_mode is not None and notify_mode not in allowed_modes(role):
        raise ValueError("Цей режим сповіщень недоступний для вибраної ролі")
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_permission(db, actor_id, "users.manage")
        row = _checked_user(db, user_id, expected_version)
        if row and row[-1]:
            raise ManagementConflict("Спочатку відновіть користувача з архіву.")
        if role != "admin" or not enabled:
            _keep_last_admin(db, row)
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
        if android_listen is not None:
            set_listener_access(db, user_id, android_listen)
            # Один дозвіл у картці керує також вручну прив'язаними профілями.
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='tailscale_user_links'").fetchone():
                for tid, login, name in db.execute("SELECT tailscale_id,login,name FROM tailscale_user_links WHERE user_id=?", (user_id,)):
                    ensure_tailscale_listener_table(db)
                    _set_listener(db, tid, login, name, android_listen and enabled)
        if radio_transmit is not _UNSET:
            set_transmit_permission(db, user_id, radio_transmit)
    return {"saved": True}


def _checked_user(db, user_id, expected_version):
    ensure_profiles(db)
    ensure_notify(db)
    ensure_archived_users(db)
    row = db.execute("""SELECT u.user_id, u.role, u.enabled, COALESCE(p.display_name,''),
        s.notify_mode, EXISTS (SELECT 1 FROM archived_users a WHERE a.user_id=u.user_id)
        FROM telegram_users u
        LEFT JOIN telegram_user_profiles p ON p.user_id=u.user_id
        LEFT JOIN telegram_user_settings s ON s.user_id=u.user_id
        WHERE u.user_id=?""", (user_id,)).fetchone()
    if row:
        row = (*row[:-1], user_id not in denied_listeners(db), transmit_permission(db, user_id), bool(row[-1]))
    if (version(row) if row else None) != expected_version:
        raise ManagementConflict("Користувач змінився. Онови список.")
    return row


def _keep_last_admin(db, row):
    if row and row[1:3] == ("admin", 1):
        admins = db.execute("SELECT COUNT(*) FROM telegram_users WHERE role='admin' AND enabled=1").fetchone()[0]
        if admins <= 1:
            raise ValueError("Не можна вимкнути або понизити останнього адміністратора")


def archive_user(db_path, actor_id, user_id, archived, expected_version):
    _valid_id(user_id)
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_permission(db, actor_id, "users.manage")
        row = _checked_user(db, user_id, expected_version)
        if row is None:
            raise ManagementConflict("Користувача не знайдено.")
        if archived:
            _keep_last_admin(db, row)
            db.execute("INSERT OR IGNORE INTO archived_users (user_id) VALUES (?)", (user_id,))
            db.execute("UPDATE telegram_users SET enabled=0 WHERE user_id=?", (user_id,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='telegram_access_requests'").fetchone():
                db.execute("DELETE FROM telegram_access_requests WHERE user_id=?", (user_id,))
            if _has_links(db):
                ensure_tailscale_listener_table(db)
                db.execute("""INSERT INTO tailscale_listener_access (tailscale_id, login, name, enabled)
                    SELECT tailscale_id, login, name, 0 FROM tailscale_user_links WHERE user_id=?
                    ON CONFLICT(tailscale_id) DO UPDATE SET enabled=0""", (user_id,))
        else:
            db.execute("DELETE FROM archived_users WHERE user_id=?", (user_id,))
    return {"saved": True}


def _has_links(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tailscale_user_links'").fetchone() is not None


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
    radio, other = set(), {owner}
    for peer in (status.get("Peer") or {}).values():
        (radio if TAG in (peer.get("Tags") or ()) else other).add(str(peer.get("UserID")))
    android_only = radio - other
    return {
        uid: (profile["LoginName"], profile.get("DisplayName") or "", uid == owner)
        for uid, profile in (status.get("User") or {}).items()
        if uid not in android_only and _TAILSCALE_ID.fullmatch(uid) and profile.get("LoginName")
    }


def list_tailscale_users(db_path, actor_id):
    with get_db(db_path) as db:
        _require_permission(db, actor_id, "users.manage")
        if _has_links(db):
            links = {uid: (login, name, target) for uid, login, name, target in db.execute(
                "SELECT tailscale_id, login, name, user_id FROM tailscale_user_links"
            )}
        else:
            links = {}
        listeners = tailscale_listener_rows(db)
        _ensure_tailscale_archive(db)
        archived = {row[0] for row in db.execute("SELECT tailscale_id FROM archived_tailscale_profiles")}
    profiles = _tailnet_profiles()
    visible = profiles or {}
    identities = {**{uid: row[:2] for uid, row in links.items()},
                  **{uid: row[:2] for uid, row in listeners.items()},
                  **{uid: row[:2] for uid, row in visible.items()}}
    items = []
    for uid, (login, name) in sorted(identities.items(), key=lambda item: item[1][0].casefold()):
        linked = links.get(uid)
        target = linked[2] if linked else None
        listener = listeners.get(uid)
        owner = uid in visible and visible[uid][2]
        items.append({"tailscale_id": uid, "login": login, "name": name, "visible": uid in visible,
                      "user_id": str(target) if target is not None else None,
                      "version": version((uid, *linked)) if linked else None,
                      "archived": uid in archived,
                      "owner": owner, "listen": owner or (listener[2] if listener else False),
                      "listen_version": version((uid, *listener)) if listener else None})
    return {"available": profiles is not None, "items": items}


def _ensure_tailscale_archive(db):
    db.execute("CREATE TABLE IF NOT EXISTS archived_tailscale_profiles (tailscale_id TEXT PRIMARY KEY)")


def _tailscale_archived(db, tailscale_id):
    _ensure_tailscale_archive(db)
    return db.execute("SELECT 1 FROM archived_tailscale_profiles WHERE tailscale_id=?", (tailscale_id,)).fetchone() is not None


def _set_listener(db, tailscale_id, login, name, enabled):
    db.execute("""INSERT INTO tailscale_listener_access VALUES (?, ?, ?, ?)
        ON CONFLICT(tailscale_id) DO UPDATE SET login=excluded.login, name=excluded.name, enabled=excluded.enabled
    """, (tailscale_id, login, name, int(enabled)))


def archive_tailscale_profile(db_path, actor_id, tailscale_id, archived, expected_version):
    if not _TAILSCALE_ID.fullmatch(tailscale_id):
        raise ValueError("Некоректний ID Tailscale")
    with get_db(db_path) as db:
        _require_permission(db, actor_id, "users.manage")
    profile = (_tailnet_profiles() or {}).get(tailscale_id) if archived else None
    if profile and profile[2]:
        raise ValueError("Не можна прибрати профіль власника")
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_permission(db, actor_id, "users.manage")
        if _has_links(db) and db.execute("SELECT 1 FROM tailscale_user_links WHERE tailscale_id=?",
                                          (tailscale_id,)).fetchone():
            raise ManagementConflict("Спочатку від’єднайте профіль від користувача.")
        current = tailscale_listener_rows(db).get(tailscale_id)
        if ((version((tailscale_id, *current)) if current else None) != expected_version
                or archived == _tailscale_archived(db, tailscale_id)):
            raise ManagementConflict("Профіль змінився. Онови список.")
        if archived:
            if not (profile or current):
                raise ManagementConflict("Профіль зараз не видно в Tailscale. Онови список.")
            ensure_tailscale_listener_table(db)
            _set_listener(db, tailscale_id, *(profile or current)[:2], False)
            db.execute("INSERT INTO archived_tailscale_profiles VALUES (?)", (tailscale_id,))
        else:
            db.execute("DELETE FROM archived_tailscale_profiles WHERE tailscale_id=?", (tailscale_id,))
    return {"saved": True}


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
            if _tailscale_archived(db, tailscale_id):
                raise ManagementConflict("Спочатку відновіть профіль з архіву.")
            if not db.execute("SELECT 1 FROM telegram_users WHERE user_id=?", (user_id,)).fetchone():
                raise ValueError("Користувача Radio 345 не знайдено")
            ensure_archived_users(db)
            if user_archived(db, user_id):
                raise ManagementConflict("Спочатку відновіть користувача з архіву.")
            login, name = profile[:2] if profile is not None else current[:2]
            db.execute("""INSERT INTO tailscale_user_links (tailscale_id, login, name, user_id) VALUES (?, ?, ?, ?)
                ON CONFLICT(tailscale_id) DO UPDATE SET user_id=excluded.user_id""",
                       (tailscale_id, login, name, user_id))
    return {"saved": True}


def link_tailnet_owner(db_path, user_id):
    """Перший адміністратор із майстра — це власник Pi: зв’язати його профіль Tailscale, якщо зв’язку ще немає."""
    _valid_id(user_id)
    owner = next(((uid, p) for uid, p in (_tailnet_profiles() or {}).items() if p[2]), None)
    if owner is None:
        return False
    tailscale_id, (login, name, _) = owner
    with get_db(db_path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS tailscale_user_links (
            tailscale_id TEXT PRIMARY KEY, login TEXT NOT NULL, name TEXT NOT NULL,
            user_id INTEGER NOT NULL REFERENCES telegram_users(user_id)
        )""")
        return db.execute("INSERT OR IGNORE INTO tailscale_user_links (tailscale_id, login, name, user_id) VALUES (?, ?, ?, ?)",
                          (tailscale_id, login, name, user_id)).rowcount == 1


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
        if enabled and _tailscale_archived(db, tailscale_id):
            raise ManagementConflict("Спочатку відновіть профіль з архіву.")
        if enabled and _has_links(db):
            ensure_archived_users(db)
            if db.execute("""SELECT 1 FROM tailscale_user_links l JOIN archived_users a ON a.user_id=l.user_id
                WHERE l.tailscale_id=?""", (tailscale_id,)).fetchone():
                raise ManagementConflict("Спочатку відновіть користувача з архіву.")
        ensure_tailscale_listener_table(db)
        current = tailscale_listener_rows(db).get(tailscale_id)
        if (version((tailscale_id, *current)) if current else None) != expected_version:
            raise ManagementConflict("Доступ до ефіру змінився. Онови список.")
        if not (profile or current):
            raise ManagementConflict("Користувача зараз не видно в Tailscale. Онови список.")
        login, name = (profile or current)[:2]
        _set_listener(db, tailscale_id, login, name, enabled)
    return {"listen": enabled, "listen_version": version((tailscale_id, login, name, enabled))}
