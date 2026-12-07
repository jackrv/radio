"""Персональні дозволи PTT й прив'язки пристроїв; лише в процесах із SQLite."""
from contextlib import closing

from shared.sqlite_connection import read_only


def has_table(db, name):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def transmit_permission(db, user_id):
    if not has_table(db, "radio_transmit_permissions"):
        return None
    row = db.execute("SELECT allowed FROM radio_transmit_permissions WHERE user_id=?", (user_id,)).fetchone()
    return bool(row[0]) if row else None


def set_transmit_permission(db, user_id, allowed):
    db.execute("CREATE TABLE IF NOT EXISTS radio_transmit_permissions(user_id INTEGER PRIMARY KEY,allowed INTEGER NOT NULL)")
    if allowed is None:
        db.execute("DELETE FROM radio_transmit_permissions WHERE user_id=?", (user_id,))
        return
    db.execute("INSERT INTO radio_transmit_permissions VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET allowed=excluded.allowed",
               (user_id, int(allowed)))


def device_bindings(db):
    table = "radio_user_devices" if has_table(db, "radio_user_devices") else "android_listeners"
    return list(db.execute(f"SELECT node_id,user_id FROM {table}")) if has_table(db, table) else []


def rights_snapshot(db_path):
    with closing(read_only(db_path)) as db:
        active = {uid for uid, in db.execute("SELECT user_id FROM telegram_users WHERE enabled=1")}
        if has_table(db, "archived_users"):
            active -= {uid for uid, in db.execute("SELECT user_id FROM archived_users")}
        denied = {uid for uid, in db.execute("SELECT user_id FROM android_listener_denials")} if has_table(db, "android_listener_denials") else set()
        def rights(uid):
            return {"enabled": uid in active, "listen": uid in active and uid not in denied,
                    "transmit": uid in active and transmit_permission(db, uid) is True}
        return {
            "nodes": {node: rights(uid) for node, uid in device_bindings(db)},
            "users": {str(tid): {**rights(uid), "transmit_override": transmit_permission(db, uid)}
                      for tid, uid in db.execute("SELECT tailscale_id,user_id FROM tailscale_user_links WHERE user_id IS NOT NULL")}
                      if has_table(db, "tailscale_user_links") else {},
        }


def enrich_connections(db_path, items):
    """Невідомі пристрої залишаються невідомими, без вгадування за назвою."""
    with closing(read_only(db_path)) as db:
        nodes = dict(device_bindings(db))
        users = dict(db.execute("SELECT tailscale_id,user_id FROM tailscale_user_links WHERE user_id IS NOT NULL")) if has_table(db, "tailscale_user_links") else {}
        names = {}
        if has_table(db, "telegram_user_profiles"):
            names = {uid: custom or name or ("@" + username if username else f"Telegram {uid}")
                     for uid, custom, name, username in db.execute("SELECT user_id,display_name,telegram_name,username FROM telegram_user_profiles")}
        result = []
        for item in items:
            uid = nodes.get(item.get("id")) or users.get(item.get("tailscale_id"))
            result.append({**item, "user_id": str(uid) if uid is not None else None,
                           "user_name": names.get(uid, f"Telegram {uid}" if uid is not None else "Не прив’язано")})
        return result
