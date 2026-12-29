"""Регулятори запису мікшера ALSA карти входу (amixer), лише Linux.

Панель показує підсилення й AGC і попереджає, якщо запис на карті вимкнено (ефір глухий).
Вибране зберігає база, а вузол застосовує при кожному відкритті входу: ALSA сама його після
перезавантаження не пам'ятає. CM108 підсилення слухається; AB17X приймає значення, але
рівень не міняє (27.11.2026) — там гучність виставляють на рації.

Карта — з назви вибраного входу «… (hw:N,M)» / «(plughw:N,M)»; для системного входу —
перша карта з регуляторами запису.
"""
import re
import subprocess
import sys

CARD = re.compile(r"\((?:plug)?hw:(\d+),\d+\)")
AGC = re.compile(r"auto gain|\bagc\b", re.I)
CONTROL = re.compile(r"^Simple mixer control '(.+)',(\d+)$")


def available(platform=None):
    return (platform or sys.platform).startswith("linux")


def _amixer(*args, run=subprocess.run):
    done = run(["amixer", *args], capture_output=True, text=True, timeout=10)
    if done.returncode:
        raise OSError((done.stderr or "amixer").strip()[:200])
    return done.stdout


def parse(text):
    """Вивід ``amixer -c N`` → регулятори, що стосуються запису."""
    controls, current = [], None
    for line in text.splitlines():
        head = CONTROL.match(line)
        if head:
            current = {"name": head[1], "index": int(head[2]), "caps": "", "min": None, "max": None,
                       "value": None, "db": None, "switch": None, "seen": False}
            controls.append(current)
            continue
        if current is None:
            continue
        line = line.strip()
        if line.startswith("Capabilities:"):
            current["caps"] = line
        elif line.startswith("Limits:"):
            limits = re.search(r"Capture (-?\d+) - (-?\d+)", line) or (
                None if "Playback" in line else re.search(r"(-?\d+) - (-?\d+)", line))
            if limits:
                current["min"], current["max"] = int(limits[1]), int(limits[2])
        elif current["seen"] is False and not line.startswith(("Capture channels", "Playback channels")):
            channel = re.match(r"^[^:]+:.*?\bCapture\b(.*)$", line)
            if not channel:
                continue
            current["seen"] = True
            part = channel[1]
            value = re.match(r"\s*(-?\d+)", part)
            if value and "cvolume" in current["caps"]:
                current["value"] = int(value[1])
            db = re.search(r"\[(-?[\d.]+)dB\]", part)
            if db:
                current["db"] = float(db[1])
            switch = re.search(r"\[(on|off)\]", part)
            if switch and "cswitch" in current["caps"]:
                current["switch"] = switch[1] == "on"
    result = []
    for c in controls:
        volume = "cvolume" in c["caps"] and c["min"] is not None and c["value"] is not None
        switch = "cswitch" in c["caps"] and c["switch"] is not None
        if not (volume or switch):
            continue
        item = {"name": c["name"], "index": c["index"], "switch": c["switch"] if switch else None}
        if volume:
            item.update(min=c["min"], max=c["max"], value=c["value"], db=c["db"])
        result.append(item)
    return result


def parse_agc(text):
    """Автопідсилення карти: {"name", "index", "on"} або None, якщо такого перемикача немає."""
    current = None
    for line in text.splitlines():
        head = CONTROL.match(line)
        if head:
            current = (head[1], int(head[2])) if AGC.search(head[1]) else None
        elif current and (state := re.search(r"\[(on|off)\]", line)):
            return {"name": current[0], "index": current[1], "on": state[1] == "on"}
    return None


def apply(device, gain, agc, run=subprocess.run):
    """Підсилення входу у відсотках (-1 — не чіпати) й AGC — на карту. OSError/TimeoutExpired — не вдалося."""
    if not available() or capture_missing(device, run):
        return
    card = card_of(device, run)
    if card is None:
        return
    text = _amixer("-c", str(card), run=run)
    volume = next((c for c in parse(text) if "max" in c), None)
    if gain >= 0 and volume:
        value = round(volume["min"] + (volume["max"] - volume["min"]) * gain / 100)
        if value != volume["value"]:
            _amixer("-c", str(card), "sset", f"{volume['name']},{volume['index']}", "capture", str(value), run=run)
    switch = parse_agc(text)
    if switch and switch["on"] != agc:
        _amixer("-c", str(card), "sset", f"{switch['name']},{switch['index']}", "on" if agc else "off", run=run)


def card_of(device, run=subprocess.run):
    """Номер карти ALSA для назви входу; None — регуляторів немає."""
    match = CARD.search(device or "")
    if match:
        return int(match[1])
    try:
        cards = re.findall(r"^card (\d+):", _amixer_cards(run), re.M)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for card in dict.fromkeys(int(c) for c in cards):
        try:
            if parse(_amixer("-c", str(card), run=run)):
                return card
        except (OSError, subprocess.TimeoutExpired):
            continue
    return None


def capture_missing(device, run=subprocess.run):
    """Чи немає карти входу: ALSA не бачить жодної карти із записом або саме тієї, що вибрана номером."""
    try:
        cards = {int(n) for n in re.findall(r"^card (\d+):", _amixer_cards(run), re.M)}
    except (OSError, subprocess.TimeoutExpired):
        return False
    match = CARD.search(device or "")
    return int(match[1]) not in cards if match else not cards


def _amixer_cards(run):
    done = run(["arecord", "-l"], capture_output=True, text=True, timeout=10)
    return done.stdout


def read(device, run=subprocess.run):
    """{"card", "controls", "error"} для вибраного входу."""
    if not available():
        return {"card": None, "controls": [], "error": None}
    if capture_missing(device, run):
        return {"card": None, "controls": [], "error": None, "missing": True}
    card = card_of(device, run)
    if card is None:
        return {"card": None, "controls": [], "error": None}
    try:
        text = _amixer("-c", str(card), run=run)
        agc = parse_agc(text)
        return {"card": card, "controls": parse(text), "error": None, "agc": agc and agc["on"]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"card": card, "controls": [], "error": f"Мікшер недоступний: {exc}"}
