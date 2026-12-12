"""Налаштування обробки, що застосовуються без перезапуску приймача.

Значення за замовчуванням — лише в config.py (тут їх не дублюємо); у SQLite
зберігаються тільки ті, що в панелі змінено відносно config.py. Тож зміна
config.py діє для всього, чого оператор не чіпав. Приймач перевіряє ревізію не
частіше ніж раз на кілька секунд. Моделі, мова й VAD — окремо, після перезапуску
(server/management/settings.py).
"""

import json
import re
import sqlite3
import time

from shared.sqlite_connection import get_db

REFRESH_INTERVAL_S = 2.0

# ключ (і атрибут config із початковим значенням): (тип, мінімум або варіанти, максимум)
FIELDS = {
    "TELEGRAM_AUTO_DELETE_HOURS": (int, 0, 47),
    "COOLDOWN_S": (float, 0.0, 120.0),
    "LOG_CALLSIGNS_ONLY": (bool, None, None),
    "GARBAGE_MIN_WORDS": (int, 4, 200),
    "GARBAGE_MIN_UNIQUE_RATIO": (float, 0.0, 1.0),
    "GARBAGE_MAX_WORDS_PER_S": (float, 1.0, 30.0),
    "GARBAGE_EXTRA_WORDS": (int, 0, 100),
    "LOW_CONFIDENCE_MAX_WORDS": (int, 0, 10),
    "LOW_CONFIDENCE_LOGPROB": (float, -5.0, 0.0),
    "MIN_RMS": (float, 0.0, 0.2),
    "LIVE_MIN_RMS": (float, 0.0, 0.2),
    "WHISPER_COMPRESSION_LIMIT": (float, 0.0, 50.0),
    "WHISPER_NO_SPEECH_PROB": (float, 0.0, 1.0),
    "WHISPER_NO_SPEECH_LOGPROB": (float, -5.0, 0.0),
    "REJECT_BARE_CALLSIGN": (bool, None, None),
    "PHRASE_FRESH_S": (int, 30, 3600),
    "TEXT_FIX_DOUBLE_OVER": (bool, None, None),
    "TEXT_FIX_JOIN_NUMBERS": (bool, None, None),
    "TEXT_FIX_I_BEFORE_CALLSIGN": (bool, None, None),
    # Вільний текст (str без варіантів): (str, None, макс. довжина).
    "SIGNAL_PTT_TEXT": (str, None, 60),
    "SIGNAL_ALERT_TEXT": (str, None, 60),
    "SIGNAL_DENIED_TEXT": (str, None, 60),
    "SELECTION_TERMS": (str, None, 3030),
    # Служби: архів, коди доби, сигнали, iPhone і Mini App (не розпізнавання).
    "RECORDINGS_RETENTION_DAYS": (int, 1, 365),
    "RECORDINGS_MAX_GB": (float, 0.25, 2048.0),
    "DAILY_CODES_CHANGE_HOUR": (int, 0, 23),
    "RADIO_SIGNALS": (bool, None, None),
    "RADIO_STREAM_MODE": (str, ("all", "watch", "commands"), None),
    "RADIO_STREAM_TRANSMIT": (bool, None, None),
    "RADIO345_NGROK_URL": (str, None, 255),
    # Звук цього пристрою (панель: Служби → Стан → «Звук»); PTT — ключ передачі з телефону.
    "RADIO_INPUT_DEVICE": (str, None, 200),
    "RADIO_OUTPUT_DEVICE": (str, None, 200),
    "RADIO_CAPTURE_PROFILE": (str, None, 60),
    "RADIO_HIGHPASS": (bool, None, None),
    "RADIO_PTT": (str, None, 80),
    "RADIO_PTT_LEAD_MS": (int, 0, 2000),
    "RADIO_PTT_TAIL_MS": (int, 0, 2000),
    # Android: вхід через Google і підпис застосунку (docs/android-radio.md).
    "RADIO345_ANDROID_URL": (str, None, 255),
    "RADIO345_ANDROID_CERT_SHA256": (str, None, 95),
    "RADIO345_ANDROID_OAUTH_ID": (str, None, 200),
    "RADIO345_ANDROID_OAUTH_SECRET": (str, None, 200),
}
# Діють після перезапуску служби (значення: служба); решта — за кілька секунд.
RESTART = {"RADIO_SIGNALS": "node", "RADIO_STREAM_MODE": "node", "RADIO_STREAM_TRANSMIT": "node",
           "RADIO345_NGROK_URL": "tunnel", "RADIO_INPUT_DEVICE": "node", "RADIO_OUTPUT_DEVICE": "node",
           "RADIO_CAPTURE_PROFILE": "node", "RADIO_HIGHPASS": "node", "RADIO_PTT": "node",
           "RADIO_PTT_LEAD_MS": "node", "RADIO_PTT_TAIL_MS": "node", "RADIO345_ANDROID_URL": "api",
           "RADIO345_ANDROID_CERT_SHA256": "api", "RADIO345_ANDROID_OAUTH_ID": "api", "RADIO345_ANDROID_OAUTH_SECRET": "api"}
# Назви пристроїв — як є (пробіли значущі для збігу), без стискання пробілів.
EXACT_TEXT = {"RADIO_INPUT_DEVICE", "RADIO_OUTPUT_DEVICE"}
# Панель не показує значення, лише «задано»; змінити можна, прочитати — ні.
SECRET = {"RADIO345_ANDROID_OAUTH_SECRET"}
PTT_SPEC = re.compile(r"none|gpio!?:(?:[A-Za-z0-9_-]+:)?\d{1,3}|serial!?:/dev/[A-Za-z0-9_./-]+:(?:rts|dtr)")
FINGERPRINT = re.compile(r"(?:[A-F0-9]{2}:){31}[A-F0-9]{2}")


class RuntimeSettingsConflict(RuntimeError):
    pass


# Значення config.py до того, як процес переписав їх збереженими (apply_config): «типово» не дрейфує.
_PRISTINE = {}


def defaults():
    import config
    return {key: kind(_PRISTINE.get(key, getattr(config, key))) for key, (kind, _, _) in FIELDS.items()}


def validate(values):
    if not isinstance(values, dict) or set(values) - set(FIELDS):
        raise ValueError("Невідомі налаштування")
    clean = {}
    for key, value in values.items():
        kind, low, high = FIELDS[key]
        if kind is str and low is None:
            if type(value) is not str or len(value.strip()) > high or any(ord(c) < 32 for c in value):
                raise ValueError(f"{key}: текст в один рядок, до {high} символів")
            clean[key] = value.strip() if key in EXACT_TEXT else " ".join(value.split())
            if clean[key]:
                clean[key] = _special(key, clean[key])
            continue
        if kind is str:
            if value not in low:
                raise ValueError(f"{key}: допустимо {', '.join(low)}")
            clean[key] = value
            continue
        if kind is bool:
            if type(value) is not bool:
                raise ValueError(f"{key}: потрібне так/ні")
        elif kind is int:
            if type(value) is not int:
                raise ValueError(f"{key}: потрібне ціле число")
        else:
            if type(value) not in (int, float) or value != value:
                raise ValueError(f"{key}: потрібне число")
            value = float(value)
        if low is not None and not low <= value <= high:
            raise ValueError(f"{key}: допустимо від {low:g} до {high:g}")
        clean[key] = value
    return clean


def _special(key, value):
    if key in ("RADIO345_NGROK_URL", "RADIO345_ANDROID_URL"):
        return _https_domain(value, key)
    if key == "RADIO_PTT" and not PTT_SPEC.fullmatch(value):
        raise ValueError("RADIO_PTT: none, gpio:17, gpio:gpiochip0:17 чи serial:/dev/ttyUSB0:rts")
    if key == "RADIO345_ANDROID_CERT_SHA256":
        value = value.upper()
        if not FINGERPRINT.fullmatch(value):
            raise ValueError("Відбиток підпису — SHA-256: 32 пари шістнадцяткових цифр через двокрапку")
    if key == "SELECTION_TERMS":
        terms = [t.strip() for t in re.split(r"[,;]", value) if t.strip()]
        if len(terms) > 30 or any(len(t) > 100 for t in terms):
            raise ValueError("SELECTION_TERMS: до 30 фраз через кому, кожна до 100 символів")
        value = ", ".join(dict.fromkeys(terms))
    return value


def stored_value(db_path, key):
    """Одне значення лише читанням (окремі процеси, як вибірка телефона); без бази — з config.py."""
    from contextlib import closing
    from shared.sqlite_connection import read_only
    try:
        with closing(read_only(db_path)) as db:
            return _read(db)[0][key]
    except sqlite3.Error:
        return defaults()[key]


def _https_domain(url, key="RADIO345_NGROK_URL"):
    from urllib.parse import urlsplit
    import re
    parsed = urlsplit(url)
    labels = (parsed.hostname or "").split(".")
    if (parsed.scheme != "https" or len(labels) < 2
            or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
            or parsed.username or parsed.password or parsed.port is not None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError(f"{key}: потрібна адреса https://домен без шляху")
    return f"https://{parsed.hostname}"


def apply_config(values, target):
    """Значення служб — в атрибути config процесу."""
    import config
    for key in FIELDS:
        if key in values:
            if target is config and key not in _PRISTINE:
                _PRISTINE[key] = getattr(config, key)
            setattr(target, key, values[key])
    if "RECORDINGS_MAX_GB" in values:
        target.RECORDINGS_MAX_BYTES = max_bytes(values)


def max_bytes(values):
    return int(values["RECORDINGS_MAX_GB"] * 1024 ** 3)


def apply_stored(db_path, target):
    """Старт процесу: збережене в панелі → config. Збій бази — лишаються значення config.py."""
    try:
        with get_db(db_path) as db:
            values, _ = _read(db)
    except (sqlite3.Error, ValueError):
        return False
    apply_config(values, target)
    return True


def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS runtime_settings (
        id INTEGER PRIMARY KEY CHECK(id = 1), values_json TEXT NOT NULL,
        revision INTEGER NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")


def _read(db):
    row = db.execute("SELECT values_json, revision FROM runtime_settings WHERE id = 1").fetchone() \
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='runtime_settings'").fetchone() else None
    stored, revision = ({}, 0) if row is None else (json.loads(row[0]), row[1])
    values = defaults()
    try:
        values.update(validate({k: v for k, v in stored.items() if k in FIELDS}))
    except ValueError:
        pass  # пошкоджений запис: безпечні початкові значення
    return values, revision


def stored_keys(db_path):
    """Ключі, збережені в базі (змінені в панелі відносно config.py)."""
    with get_db(db_path) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runtime_settings'").fetchone():
            return []
        row = db.execute("SELECT values_json FROM runtime_settings WHERE id = 1").fetchone()
    return sorted(json.loads(row[0])) if row else []


def read_runtime_settings(db_path, *, reveal=True):
    """``reveal=False`` — для панелі: секрети замінено на «задано»/порожньо."""
    with get_db(db_path) as db:
        values, revision = _read(db)
    if not reveal:
        values = {k: ("задано" if v else "") if k in SECRET else v for k, v in values.items()}
    return {"values": values, "secret": sorted(SECRET), "revision": revision, "defaults": defaults(),
            "restart": RESTART,
            "limits": {k: ({"type": "text", "max": high} if kind is str and low is None else
                           {"type": "str", "choices": list(low)} if kind is str else
                           {"min": low, "max": high, "type": kind.__name__})
                       for k, (kind, low, high) in FIELDS.items()}}


def write_runtime_settings(db_path, values, expected_revision):
    clean = validate(values)
    with get_db(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure(db)
        current, revision = _read(db)
        if revision != expected_revision:
            raise RuntimeSettingsConflict("Налаштування змінено в іншому вікні. Онови сторінку.")
        current.update(clean)
        # Лише відмінне від config.py: інакше зміна config.py вже ні на що б не впливала.
        base = defaults()
        changed = {key: value for key, value in current.items() if value != base[key]}
        db.execute("""INSERT INTO runtime_settings (id, values_json, revision) VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET values_json = excluded.values_json, revision = excluded.revision,
            updated_at = CURRENT_TIMESTAMP""", (json.dumps(changed), revision + 1))
    return {"saved": True, "revision": revision + 1, "values": current}


class LiveRuntimeSettings:
    """Застосовує нові значення через ``apply(values)``; помилка бази — лишаються попередні."""

    def __init__(self, db_path, apply, log=None, *, interval=REFRESH_INTERVAL_S, clock=time.monotonic):
        self.db_path = db_path
        self.apply = apply
        self.log = log
        self.interval = interval
        self.clock = clock
        self.revision = None
        self.values = None
        self._checked = None
        self._failed = False

    def refresh(self, force=False):
        now = self.clock()
        if not force and self._checked is not None and now - self._checked < self.interval:
            return False
        self._checked = now
        try:
            with get_db(self.db_path) as db:
                values, revision = _read(db)
        except (sqlite3.Error, ValueError):
            if self.log is not None and not self._failed:
                self.log.warning("Налаштування обробки недоступні; використовую попередні")
            self._failed = True
            return False
        self._failed = False
        if revision == self.revision and not force:
            return False
        changed = self.revision is not None
        self.apply(values)
        self.values, self.revision = values, revision
        try:
            from shared.diagnostics import runtime
            runtime.gauge("runtime_settings.revision", revision)
        except Exception:
            pass
        if self.log is not None and changed:
            self.log.info("Налаштування обробки оновлено без перезапуску (ревізія %d)", revision)
        return True
