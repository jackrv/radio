"""Майстер першого ввімкнення: стан кроків і звідки беруться налаштування (лише читання).

Кожен крок спершу перевіряє, що вже налаштовано: на робочій Pi майстер показує «готово»
і нічого не змінює. Дії кроків — окремо. Мережа тут не потрібна: оновлення з GitHub
перевіряє своя картка (/api/pi/updates), бота — окрема перевірка токена.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

DONE, TODO, SKIP, UNKNOWN = "done", "todo", "skip", "unknown"

# Ключі .env, які мають переїхати в базу чи панель (секрети показуємо лише як «задано»).
# Ключі .env, які служби переносять у базу (shared/env_migration.py); True — секрет, значення не показуємо.
# Застарілі (більше не читаються) — щоб майстер підказав їх видалити.
SECRET_ENV = {"TELEGRAM_BOT_TOKEN", "RADIO345_ANDROID_OAUTH_SECRET"}
OBSOLETE_ENV = ("TELEGRAM_CHAT_ID", "RADIO_STREAM_LISTENER_LOGINS", "RADIO345_PROFILE", "RADIO345_PANEL_HOST",
                "RADIO_SPOOL", "RADIO_STREAM", "RADIO_DEBUG_AUDIO", "RADIO345_AUTO_PUBLISH_PAGES")


def _env_keys():
    from shared.env_migration import KEYS
    return {**{key: key in SECRET_ENV for key in KEYS}, **{key: False for key in OBSOLETE_ENV}}


def _run(args, run=subprocess.run, timeout=5):
    try:
        done = run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def step(id_, title, state, summary, **details):
    return {"id": id_, "title": title, "state": state, "summary": summary, "details": details}


def wifi_step(run=subprocess.run):
    if not sys.platform.startswith("linux") or not shutil.which("nmcli"):
        return step("wifi", "Мережа", SKIP, "Не Pi: мережею керує система")
    from server.wifi_setup import AP_NAME, split_terse
    out = _run(["nmcli", "-t", "-f", "TYPE,STATE,CONNECTION", "device"], run)
    if out is None:
        return step("wifi", "Мережа", UNKNOWN, "NetworkManager не відповідає")
    for line in out.splitlines():
        kind, state, name = (split_terse(line) + ["", "", ""])[:3]
        if kind in ("ethernet", "wifi") and state == "connected":
            if name == AP_NAME:
                return step("wifi", "Мережа", TODO, "Мережі немає: працює точка налаштування")
            label = "кабель" if kind == "ethernet" else "Wi-Fi"
            return step("wifi", "Мережа", DONE, f"Під'єднано: {label} «{name}»", kind=kind, connection=name)
    return step("wifi", "Мережа", TODO, "Немає під'єднаної мережі")


def tailscale_step(status_fn=None):
    if status_fn is None:
        from shared.radio_stream import _tailscale_status as status_fn
    try:
        status = status_fn()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        status = None
    if not status:
        return step("tailscale", "Tailscale", TODO, "Tailscale не встановлено або не запущено")
    backend = status.get("BackendState", "")
    me = status.get("Self") or {}
    name = (me.get("DNSName") or "").rstrip(".")
    if backend == "Running":
        return step("tailscale", "Tailscale", DONE, f"Підключено: {name or me.get('HostName', '')}",
                    name=name, ips=me.get("TailscaleIPs") or [], key_expiry=me.get("KeyExpiry"))
    if backend == "NeedsLogin":
        return step("tailscale", "Tailscale", TODO, "Потрібен вхід в обліковий запис")
    return step("tailscale", "Tailscale", TODO, f"Стан: {backend or 'невідомо'}")


def update_step(root, run=subprocess.run):
    if not (Path(root) / ".git").is_dir():
        return step("update", "Код radio345", TODO, "Не git-копія GitHub: оновлення недоступне")
    commit = (_run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], run) or "").strip()
    if not commit:
        return step("update", "Код radio345", UNKNOWN, "Не вдалося прочитати коміт")
    return step("update", "Код radio345", DONE, f"Git-копія GitHub · {commit}", commit=commit)


def _count(db, table):
    try:
        return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    except sqlite3.Error:
        return 0


def database_step(db_path):
    path = Path(db_path)
    if not path.is_file():
        return step("database", "База", TODO, "Бази ще немає: перенести стару чи почати з нуля")
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        entries, events = _count(db, "dictionary_entries"), _count(db, "radio_events")
    if not entries:
        return step("database", "База", TODO, "База порожня: немає словника", entries=0, events=events)
    return step("database", "База", DONE, f"Словник: {entries}, подій: {events}", entries=entries, events=events)


def telegram_step(db_path, token):
    from server.dictionary_setup import has_active_admin
    admin = has_active_admin(db_path)
    if not token:
        return step("telegram", "Telegram", TODO, "Бота ще не під'єднано", token=False, admin=admin)
    if not admin:
        return step("telegram", "Telegram", TODO, "Бот є, адміністратора ще немає",
                    token=True, admin=False)
    return step("telegram", "Telegram", DONE, "Бот і адміністратор є", token=True, admin=True)


def sound_step(root, read_choice=None, read_mixer=None):
    from shared import audio_choice, mixer
    choice = (read_choice or audio_choice.read)(root)
    device = choice["values"].get("RADIO_INPUT_DEVICE", "")
    if not device:
        return step("sound", "Звук", TODO, "Звукову карту не вибрано", device="")
    state = (read_mixer or mixer.read)(device)
    if state.get("error"):
        return step("sound", "Звук", UNKNOWN, state["error"], device=device)
    card = state.get("card")
    summary = f"Вхід: {device}" + (f" · карта {card}" if card is not None else "")
    return step("sound", "Звук", DONE, summary, device=device, card=card,
                env_override="RADIO_INPUT_DEVICE" in choice.get("env_override", []))


def sources(root, db_path, env_file=None):
    """Звідки беруться налаштування: що ще лежить у .env і скільки змінено в базі."""
    from shared.runtime_settings import read_runtime_settings
    try:
        from dotenv import dotenv_values
        env = dotenv_values(env_file or Path(root) / ".env")
    except ImportError:
        env = {}
    try:
        from shared.env_migration import in_database
        moved = in_database(db_path)
    except Exception:
        moved = set()
    keys = _env_keys()
    in_env = [{"key": key, "value": "задано" if secret else (env[key] or ""),
               "moved": key in moved or key in OBSOLETE_ENV}
              for key, secret in keys.items() if env.get(key)]
    other = sorted(key for key, value in env.items() if value and key not in keys)
    try:
        current = read_runtime_settings(db_path)
        changed = sorted(k for k, v in current["values"].items() if v != current["defaults"].get(k))
    except (sqlite3.Error, OSError):
        changed = []
    return {"env": in_env, "env_other": other, "database": changed}


def collect(root, db_path, token, *, run=subprocess.run, tailscale=None):
    steps = []
    for make in (lambda: wifi_step(run), lambda: tailscale_step(tailscale), lambda: update_step(root, run),
                 lambda: database_step(db_path), lambda: telegram_step(db_path, token),
                 lambda: sound_step(root)):
        try:
            steps.append(make())
        except Exception as exc:  # крок не валить увесь майстер
            steps.append(step("error", "Крок", UNKNOWN, f"Помилка перевірки: {exc}"))
    return {"steps": steps, "sources": sources(root, db_path),
            "ready": all(s["state"] in (DONE, SKIP) for s in steps), "platform": sys.platform,
            "host": os.uname().nodename}
