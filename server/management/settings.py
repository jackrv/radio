"""Налаштування розпізнавання, що діють після перезапуску приймача."""
import json
import config
from shared.sqlite_connection import get_db
from shared.user_store import _require_permission
from shared.management.common import ManagementConflict
from server.tiny_recognizer import whisper_model


SETTING_KEYS = ("VAD_LEVEL", "SILENCE_END_MS", "MIN_SPEECH_MS", "MAX_SEGMENT_S")


def _settings(db):
    db.execute("""CREATE TABLE IF NOT EXISTS recognition_settings (
        id INTEGER PRIMARY KEY CHECK (id=1), values_json TEXT NOT NULL, revision INTEGER NOT NULL
    )""")
    row = db.execute("SELECT values_json, revision FROM recognition_settings WHERE id=1").fetchone()
    values = {key: getattr(config, key) for key in SETTING_KEYS}
    if row:
        values.update({k: v for k, v in json.loads(row[0]).items() if k in SETTING_KEYS})
    return {"values": values, "revision": row[1] if row else 0, "defaults": {key: getattr(config, key) for key in SETTING_KEYS},
            "requires_restart": True, "whisper_model": whisper_model(config), "language": config.LANGUAGE}


def read_settings(db_path):
    with get_db(db_path) as db:
        return _settings(db)


def write_settings(db_path, actor_id, values, revision):
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _require_permission(db, actor_id, "settings.write")
        if _settings(db)["revision"] != revision:
            raise ManagementConflict("Налаштування змінилися. Онови сторінку.")
        # Лише відмінне від config.py: тоді зміна config.py діє для всього, чого не чіпали в панелі.
        changed = {key: value for key, value in values.items() if key in SETTING_KEYS and value != getattr(config, key)}
        db.execute("""INSERT INTO recognition_settings (id, values_json, revision) VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET values_json=excluded.values_json, revision=excluded.revision
        """, (json.dumps(changed), revision + 1))
        return _settings(db)


def apply_startup_settings(db_path, target):
    settings = read_settings(db_path)["values"]
    for key in SETTING_KEYS:
        setattr(target, key, settings[key])
