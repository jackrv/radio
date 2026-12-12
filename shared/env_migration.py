"""Одноразове перенесення налаштувань із .env і .local-audio.json у базу: далі — лише база й панель.

Переносимо, лише якщо в базі значення ще немає, тож збережене в панелі ніколи не перезаписується.
Сам .env не змінюємо: майстер показує рядки, які вже можна видалити. .local-audio.json після
перенесення видаляємо — його писала сама панель.
"""
import logging
import sqlite3
from pathlib import Path

# ключ .env → налаштування в базі (runtime_settings); токен — окремо (shared.bot_settings)
RUNTIME_KEYS = ("RADIO345_NGROK_URL", "RADIO_STREAM_MODE", "RADIO_INPUT_DEVICE", "RADIO_OUTPUT_DEVICE",
                "RADIO_CAPTURE_PROFILE", "RADIO_PTT", "RADIO345_ANDROID_URL", "RADIO345_ANDROID_CERT_SHA256",
                "RADIO345_ANDROID_OAUTH_ID", "RADIO345_ANDROID_OAUTH_SECRET")
KEYS = ("TELEGRAM_BOT_TOKEN",) + RUNTIME_KEYS


def env_values(root):
    try:
        from dotenv import dotenv_values
    except ImportError:
        return {}
    path = Path(root) / ".env"
    if not path.is_file():
        return {}
    return {k: (v or "").strip() for k, v in dotenv_values(path).items() if k in KEYS and (v or "").strip()}


def in_database(db_path):
    """Які з KEYS уже є в базі (для майстра: рядок у .env можна видалити)."""
    from shared import bot_settings
    from shared.runtime_settings import stored_keys
    found = set()
    if bot_settings.stored_token(db_path):
        found.add("TELEGRAM_BOT_TOKEN")
    try:
        found |= set(stored_keys(db_path)) & {*RUNTIME_KEYS, "RADIO_HIGHPASS"}
    except (sqlite3.Error, OSError, ValueError):
        pass
    return found


def migrate(root, db_path, log=None):
    """Повертає перенесені ключі. Збій не зупиняє службу: тоді просто нічого не перенесено."""
    log = log or logging.getLogger("radio")
    from shared import audio_choice
    audio = audio_choice.legacy(root)
    env = {**audio, **env_values(root)}   # .env раніше був важливіший за файл звуку
    if not env or not Path(db_path).is_file():
        return []
    moved = []
    try:
        present = in_database(db_path)
        from shared import bot_settings
        token = env.get("TELEGRAM_BOT_TOKEN", "")
        if token and "TELEGRAM_BOT_TOKEN" not in present and bot_settings.valid_token(token):
            bot_settings.save_token(db_path, token)
            moved.append("TELEGRAM_BOT_TOKEN")
        values = {k: env[k] for k in (*RUNTIME_KEYS, "RADIO_HIGHPASS") if k in env and k not in present}
        if values:
            from shared.runtime_settings import defaults, read_runtime_settings, validate, write_runtime_settings
            clean, base = {}, defaults()
            for key, value in values.items():
                try:
                    clean.update(validate({key: value}))
                except ValueError:
                    log.warning("%s у .env некоректний — не перенесено в базу", key)
            clean = {k: v for k, v in clean.items() if v != base[k]}   # типове значення переносити нема чого
            if clean:
                write_runtime_settings(db_path, clean, read_runtime_settings(db_path)["revision"])
                moved += sorted(clean)
    except (sqlite3.Error, OSError, RuntimeError) as exc:
        log.warning("Перенесення .env у базу не вдалося: %s", exc)
        return moved
    if audio:
        from shared.paths import place
        place(Path(root), audio_choice.LEGACY_FILE).unlink(missing_ok=True)   # уже в базі
    if moved:
        log.info("Перенесено з .env у базу: %s — ці рядки .env більше не потрібні", ", ".join(moved))
    return moved
