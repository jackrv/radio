"""Вибір звуку пристрою — у базі (shared/runtime_settings.py), як решта налаштувань панелі.

Вузол бази не відкриває: значення доходять до нього через control.json (server/node_bridge.py)
і діють після перезапуску ефіру. Старий .local-audio.json один раз переноситься в базу
(shared/env_migration.py).
"""
import json
import subprocess
import sys
from pathlib import Path

from shared.paths import place

ROOT = Path(__file__).resolve().parent.parent
LEGACY_FILE = ".local-audio.json"
KEYS = ("RADIO_INPUT_DEVICE", "RADIO_OUTPUT_DEVICE")


def _db(root):
    return place(Path(root), "events.db")


def _conflict():
    from shared.runtime_settings import RuntimeSettingsConflict
    return RuntimeSettingsConflict


class Conflict(Exception):
    pass


def read(root=ROOT):
    from shared.runtime_settings import read_runtime_settings
    current = read_runtime_settings(_db(root))
    return {"values": {key: current["values"][key] for key in KEYS}, "revision": current["revision"],
            "env_override": []}


def write(root, values, revision):
    from shared.runtime_settings import write_runtime_settings
    try:
        write_runtime_settings(_db(root), {key: values.get(key, "") for key in KEYS}, revision)
    except _conflict() as exc:
        raise Conflict(str(exc)) from None
    return read(root)


def highpass(root=ROOT):
    """Галочка «Зрізати гул нижче 200 Гц» (shared/highpass.py); діє з перезапуску ефіру."""
    from shared.runtime_settings import read_runtime_settings
    return read_runtime_settings(_db(root))["values"]["RADIO_HIGHPASS"]


def set_highpass(root, enabled):
    from shared.runtime_settings import read_runtime_settings, write_runtime_settings
    if type(enabled) is not bool:
        raise ValueError("Перемикач має бути так/ні")
    db = _db(root)
    write_runtime_settings(db, {"RADIO_HIGHPASS": enabled}, read_runtime_settings(db)["revision"])
    return {"highpass": enabled}


def legacy(root):
    """Вміст старого .local-audio.json (для перенесення) або {}."""
    try:
        data = json.loads(place(Path(root), LEGACY_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    values = data.get("values") if isinstance(data.get("values"), dict) else {}
    found = {k: v for k, v in values.items() if k in KEYS and isinstance(v, str)}
    if type(data.get("highpass")) is bool:
        found["RADIO_HIGHPASS"] = data["highpass"]
    return found


def listing(root=ROOT):
    """Вибір і список. Список — в окремому процесі: свіжий після USB і без PortAudio в панелі."""
    from shared import mixer
    settings = read(root)
    result = {"settings": settings, "devices": None, "error": None, "highpass": highpass(root),
              "mixer": mixer.read(settings["values"].get("RADIO_INPUT_DEVICE", ""))}
    try:
        run = subprocess.run([sys.executable, "-m", "shared.audio_devices", "--json"], cwd=ROOT,
                             capture_output=True, text=True, timeout=15)
        if run.returncode:
            raise ValueError
        result["devices"] = json.loads(run.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        result["error"] = "Не вдалося отримати список звукових пристроїв"
    return result
