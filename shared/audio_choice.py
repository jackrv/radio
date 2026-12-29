"""Вибір звуку пристрою — у базі (shared/runtime_settings.py), як решта налаштувань панелі.

Вузол бази не відкриває: значення доходять до нього через control.json (server/node_bridge.py)
і діють після перезапуску ефіру.
"""
import json
import subprocess
import sys
from pathlib import Path

from shared.paths import place

ROOT = Path(__file__).resolve().parent.parent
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
    return {"values": {key: current["values"][key] for key in KEYS}, "revision": current["revision"]}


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


def set_mixer(root, gain=None, agc=None):
    """Підсилення (%) й AGC: у базу й одразу на карту; після перезавантаження їх поверне вузол."""
    from shared import mixer
    from shared.runtime_settings import read_runtime_settings, write_runtime_settings
    db = _db(root)
    values = {k: v for k, v in (("RADIO_INPUT_GAIN", gain), ("RADIO_INPUT_AGC", agc)) if v is not None}
    write_runtime_settings(db, values, read_runtime_settings(db)["revision"])
    current = read_runtime_settings(db)
    device = current["values"]["RADIO_INPUT_DEVICE"]
    error = None
    try:
        mixer.apply(device, current["values"]["RADIO_INPUT_GAIN"], current["values"]["RADIO_INPUT_AGC"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        error = f"Збережено, але карта не прийняла значення: {exc}"
    return {"mixer": mixer.read(device), "revision": current["revision"], "error": error}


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
