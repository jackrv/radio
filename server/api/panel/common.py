"""Спільні дані панелі: стан, діагностика, події за годинами."""
import hashlib
import hmac
import json
import math
import time
from pathlib import Path
import re

from shared.sqlite_connection import get_db
from shared.db_backup import auto_backups
from shared.user_notify_store import effective_mode

ROOT = Path(__file__).resolve().parents[3]




def session_value(capability):
    """Сесія виводиться з постійного ключа: закладка працює й після перезапуску панелі."""
    return hmac.new(capability.encode(), b"radio345-local-session", hashlib.sha256).hexdigest()


def events_by_hour(db_path, hours=24, now=None):
    """Кількість подій за кожну з останніх ``hours`` годин (найстаріша — перша)."""
    now = time.time() if now is None else now
    start = int(now // 3600 - hours + 1) * 3600
    counts = [0] * hours
    with get_db(db_path) as db:
        rows = db.execute(
            "SELECT CAST(strftime('%s', ts) AS INTEGER) FROM radio_events WHERE ts >= datetime(?, 'unixepoch')",
            (start,),
        ).fetchall()
    for (stamp,) in rows:
        if stamp is not None and stamp >= start:
            index = int((stamp - start) // 3600)
            if 0 <= index < hours:
                counts[index] += 1
    return {"start": start, "counts": counts}


def events_week(db_path, now=None):
    """Події за 7 місцевих діб × 24 години (найстаріша доба — перша) для теплової карти «Огляду»."""
    import datetime
    now = time.time() if now is None else now
    today = datetime.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - datetime.timedelta(days=6)
    grid = [[0] * 24 for _ in range(7)]
    with get_db(db_path) as db:
        rows = db.execute("SELECT CAST(strftime('%s', ts) AS INTEGER) FROM radio_events WHERE ts >= datetime(?, 'unixepoch')",
                          (int(first.timestamp()),)).fetchall()
    for (stamp,) in rows:
        if stamp is None:
            continue
        at = datetime.datetime.fromtimestamp(stamp)
        day = (at.date() - first.date()).days
        if 0 <= day < 7:
            grid[day][at.hour] += 1
    return {"days": [(first + datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)], "counts": grid}


def callsigns_day(db_path, now=None, limit=10):
    """Найчастіші позивні подій за останні 24 години: [{name, count}]; одна подія рахує позивний раз."""
    now = time.time() if now is None else now
    counts = {}
    with get_db(db_path) as db:
        rows = db.execute("SELECT callsigns FROM radio_events WHERE ts >= datetime(?, 'unixepoch')", (int(now - 86400),)).fetchall()
    for (text,) in rows:
        for name in {part.strip() for part in (text or "").split(",") if part.strip()}:
            counts[name] = counts.get(name, 0) + 1
    top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [{"name": name, "count": count} for name, count in top]


def users_overview(db_path):
    with get_db(db_path) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "telegram_users" not in tables:
            return []
        profiles = "telegram_user_profiles" in tables
        settings = "telegram_user_settings" in tables
        rows = db.execute(f"""SELECT u.user_id, u.role, u.enabled,
                {"COALESCE(NULLIF(p.display_name,''), NULLIF(p.telegram_name,''), '')" if profiles else "''"},
                {"COALESCE(p.username,'')" if profiles else "''"},
                {"s.notify_mode" if settings else "NULL"}
            FROM telegram_users u
            {"LEFT JOIN telegram_user_profiles p ON p.user_id=u.user_id" if profiles else ""}
            {"LEFT JOIN telegram_user_settings s ON s.user_id=u.user_id" if settings else ""}
            ORDER BY u.role='admin' DESC, u.role='editor' DESC, u.user_id""").fetchall()
    return [{"user_id": uid, "role": role, "enabled": bool(enabled), "name": name, "username": username,
             "mode": effective_mode(role, mode) if enabled else "off"}
            for uid, role, enabled, name, username, mode in rows]


def backups_overview(directory):
    items = []
    for path in auto_backups(directory):
        stat = path.stat()
        items.append({"name": path.name, "size": stat.st_size, "created": stat.st_mtime})
    return items


def read_diagnostics(path):
    path = Path(path)
    if not path.is_file():
        return {"available":False}
    if path.stat().st_size > 2_000_000:
        raise ValueError("Файл діагностики завеликий")
    data = json.loads(path.read_text())
    return with_bot(diagnostics_view(data), path.with_name(BOT_DIAGNOSTICS))


BOT_DIAGNOSTICS = "diagnostics-bot.json"   # пише server.bot_service
BOT_FRESH_S = 120.0                        # знімок пишеться щонайменше раз на 30 с


def with_bot(view, path, now=None):
    """Додати лічильники Telegram зі знімка служби бота; давній чи завершений знімок — бот не працює."""
    try:
        if not path.is_file() or path.stat().st_size > 2_000_000:
            return view
        bot = diagnostics_view(json.loads(path.read_text()))
    except (OSError, ValueError):
        return view
    for part in ("counters", "gauges", "timings"):
        mine = {k: v for k, v in (bot.get(part) or {}).items() if k.startswith(("telegram.", "workers.telegram"))}
        if mine:
            view[part] = {**(view.get(part) or {}), **mine}
    updated = bot.get("updated_at")
    stale = not isinstance(updated, (int, float)) or (time.time() if now is None else now) - updated > BOT_FRESH_S
    if stale or bot.get("session_status") == "finished":
        view.setdefault("gauges", {})["workers.telegram_alive"] = False
    return view


def diagnostics_view(data):
    if not isinstance(data, dict):
        raise ValueError("Некоректний знімок діагностики")
    # Telemetry only; ignore any future unrelated root fields and arbitrary strings.
    def numbers(value):
        if value is None or type(value) is bool: return value
        if type(value) in (int,float): return value if math.isfinite(value) else None
        if isinstance(value,list): return [numbers(x) for x in value[:128]]
        if isinstance(value,dict): return {k:numbers(v) for k,v in value.items() if isinstance(k,str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,90}",k)}
        if value in ("ready","ready_fallback","low_rms","empty_text","garbage","blacklist","low_confidence","dictionary_echo","stale","error","whisper_error","discarded","adc","callback","s","ratio",
                     "ok","stuck","failing","loading","failed","disabled"): return value
        # Короткий hex-відбиток (ревізія словників) — не довільний текст.
        if isinstance(value,str) and re.fullmatch(r"[0-9a-f]{8,16}", value): return value
        return None
    result = {"available":True, **{k:numbers(data[k]) for k in ("schema","started_at","updated_at","ended_at","counters","gauges","timings","asr_latency") if k in data}}
    if isinstance(data.get("session"), str) and re.fullmatch(r"[0-9a-f]{32}", data["session"]):
        result["session"] = data["session"]
    if data.get("session_status") in ("running", "finished"):
        result["session_status"] = data["session_status"]
    return result
