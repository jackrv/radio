"""Значення за замовчуванням Radio 345 — єдине місце в коді.

Частину з них оператор перекриває в локальній панелі («Розпізнавання → Налаштування»);
у базі зберігається лише змінене відносно цього файла, тож зміна тут діє для всього,
чого в панелі не чіпали. Поточні значення й «типово» видно в панелі.

- Без перезапуску («Обробка без перезапуску»): COOLDOWN_S, LOG_CALLSIGNS_ONLY,
  GARBAGE_*, LOW_CONFIDENCE_*, MIN_RMS, WHISPER_COMPRESSION_LIMIT, WHISPER_NO_SPEECH_*,
  REJECT_BARE_CALLSIGN, PHRASE_FRESH_S, TEXT_FIX_*,
  (shared/runtime_settings.py).
- Після перезапуску приймача («Розпізнавання»): VAD_LEVEL, SILENCE_END_MS,
  MIN_SPEECH_MS, MAX_SEGMENT_S (server/management/settings.py).
- Служби, звук, Android, Mini App — теж у панелі (shared/runtime_settings.py).
- Решта — лише тут, діє після перезапуску.
"""
from pathlib import Path

# ---------- Моделі й обробка ----------

LANGUAGE = "uk"
BASE_DIR = Path(__file__).resolve().parent

from shared.paths import DATA, place

DB_PATH = str(place(BASE_DIR, "events.db"))
# Основна модель Pi з 11.12.2026: донавчена Whisper tiny (CTranslate2 INT8, faster-whisper на CPU).
# Є model.bin у цій папці — розпізнає вона, вузол Mac не потрібен. На 120 фразах лінії 11.12 крізь
# увесь конвеєр: без правок 84 проти 39 у Mac, коди доби 79/86 проти 75/86 (docs/reports/2026-12-11-tiny-v5.md).
TINY_MODEL_DIR = place(BASE_DIR, ".local-models") / "whisper-tiny"
TINY_THREADS = 2   # на Pi 2 потоки швидші за 3: RTF 0,24 проти 0,42
LOG_PATH = place(BASE_DIR, "radio.log")
DIAGNOSTICS_PATH = place(BASE_DIR, "diagnostics.json")
(BASE_DIR / DATA).mkdir(mode=0o700, exist_ok=True)
# Приватні знімки кожної сесії: до 14 днів, 100 сесій і 50 МіБ.
DIAGNOSTICS_HISTORY_DAYS = 14
DIAGNOSTICS_HISTORY_MAX_SESSIONS = 100
DIAGNOSTICS_HISTORY_MAX_BYTES = 50 * 1024 * 1024
# Видалення лише нових копій фраз у Telegram; 0 — вимкнено. WAV і розмітка лишаються.
TELEGRAM_AUTO_DELETE_HOURS = 0
# COOLDOWN_S, LOG_CALLSIGNS_ONLY і GARBAGE_* — початкові значення; змінюються в
# локальній панелі («Налаштування → Обробка без перезапуску»).
COOLDOWN_S = 3.0
LOG_CALLSIGNS_ONLY = True
# «Наживо» на телефоні через Tailscale (docs/iphone-radio.md): вузол слухає свою адресу 100.x.
# Режим — як особисті режими Telegram (all / watch / commands); змінюється в панелі.
RADIO_STREAM_PORT = 8346
RADIO_STREAM_MODE = "watch"
# PTT з iPhone. Поки передавача немає — звук грає на динаміках Mac (перевірка);
# на час передачі приймач не слухає мікрофон (напівдуплекс), див. docs/iphone-radio.md.
RADIO_STREAM_TRANSMIT = True
# Звук — у панелі (Служби → Стан → «Звук»), зберігається в базі. Пристрої — за частиною назви;
# порожньо — системні. Список: .venv/bin/python -m shared.audio_devices.
RADIO_INPUT_DEVICE = "USB"
# Профіль каналу запису в архіві (напр. pi-webcam, pi-cable): межа між різним звуком
# для статистики й навчання. Порожньо — назва вхідного пристрою.
RADIO_CAPTURE_PROFILE = ""
RADIO_OUTPUT_DEVICE = ""
RADIO_INPUT_GAIN = -1    # підсилення входу карти, %; -1 — як на карті (shared/mixer.py)
RADIO_INPUT_AGC = False  # автопідсилення карти: для лінії з рації вимкнено
RADIO_HIGHPASS = False   # зріз гулу нижче 200 Гц і вирізи 250–550 Гц (shared/highpass.py)
# Ключ PTT: none | gpio:17 | gpio:gpiochip0:17 | serial:/dev/ttyUSB0:rts (див. shared/ptt_key.py).
RADIO_PTT = "none"
RADIO_PTT_LEAD_MS = 150   # від натискання ключа до звуку
RADIO_PTT_TAIL_MS = 200   # ключ ще тримається після останнього звуку
# Android (docs/android-radio.md): публічна адреса API, відбиток підпису застосунку, OAuth Google.
RADIO345_ANDROID_URL = ""
RADIO345_ANDROID_CERT_SHA256 = ""
RADIO345_ANDROID_OAUTH_ID = ""
RADIO345_ANDROID_OAUTH_SECRET = ""
# Довга фраза — сміття Whisper, якщо слів ≥ MIN_WORDS і (унікальних < RATIO або
# слів більше ніж тривалість × MAX_WORDS_PER_S + EXTRA_WORDS).
GARBAGE_MIN_WORDS = 12
GARBAGE_MIN_UNIQUE_RATIO = 0.25
GARBAGE_MAX_WORDS_PER_S = 5.0
GARBAGE_EXTRA_WORDS = 3
# Короткий текст із низькою впевненістю Whisper — вигадка на звуку без мовлення:
# не більше LOW_CONFIDENCE_MAX_WORDS слів і avg_logprob нижче LOW_CONFIDENCE_LOGPROB
# (на розмічених записах: −57 зі 168 галюцинацій, −1 із 59 записів мовлення).
# Фраза з командою чи позивним із номером не відкидається.
LOW_CONFIDENCE_MAX_WORDS = 2
LOW_CONFIDENCE_LOGPROB = -0.7
# Шматки відповіді Whisper, що відкидаються мовчки (shared/whisper_result.py; 0 — вимкнено), docs/filters.md:
WHISPER_COMPRESSION_LIMIT = 2.4   # зациклення: стиснення шматка вище
# Тиша для tiny (11.12.2026): шум 18 → 5 записів із текстом, пропущеного мовлення 0 на 481 фразі лінії.
# Для large-v3 на Mac було 0,6 / −0,8.
WHISPER_NO_SPEECH_PROB = 0.99     # тиша: no_speech_prob вище…
WHISPER_NO_SPEECH_LOGPROB = -0.2  # …і впевненість нижче
REJECT_BARE_CALLSIGN = True       # відкидати одиночний позивний без номера й команд
# Виправлення тексту після словника (shared/template_text.py); вимикачі — у панелі.
TEXT_FIX_DOUBLE_OVER = True        # «прийом, прийом» → «прийнято, прийом»
TEXT_FIX_JOIN_NUMBERS = True       # «Клен, 700, 73» → «Клен 773», якщо номер є в словнику
TEXT_FIX_I_BEFORE_CALLSIGN = True  # «Клен 700 і Клен 708» → «… я Клен 708»
# Фраза, старша за це (служба стояла, черга), лише в архів — без події й Telegram, щоб не сповіщати про давнє.
PHRASE_FRESH_S = 300

# Підказку tiny складає сама — лише з кодів доби запису (server/tiny_recognizer.py). Прибрано 11.12.2026
# як неможливі для tiny: повна підказка (список «Підказка Whisper», код доби, назви словників), другий шанс
# без підказки й відсів переліку назв із підказки. Для large-v3 вони лишилися в лабораторії (lab/asr_lab).

# Коди доби (shared/daily_codes.py) змінюються о цій годині місцевого часу:
# коди «17.11» діють з 16.11 20:00 до 17.11 20:00.
DAILY_CODES_CHANGE_HOUR = 20
MIN_RMS = 0.02
LIVE_MIN_RMS = 0.0   # «Наживо» на iPhone: тихіше не передавати (server/live_gate.py); 0 — вимкнено

# Нарезка фраз и VAD
SR = 16000
FRAME_MS = 30
FRAME_LEN = SR * FRAME_MS // 1000

SILENCE_END_MS = 600
MIN_SPEECH_MS = 500
MAX_SEGMENT_S = 20
PREROLL_MS = 500
VAD_LEVEL = 2
# Службові сигнали рації (тангента, нове повідомлення) — окремі записи без Whisper
# із текстом із налаштувань (shared/radio_signals.py).
RADIO_SIGNALS = True
SIGNAL_PTT_TEXT = "Моя передача"
SIGNAL_ALERT_TEXT = "Повідомлення"
SIGNAL_DENIED_TEXT = "Відмова передачі"
# Фрази «Вибірки» на телефонах (через кому): задаються в панелі, телефон лише обирає день.
SELECTION_TERMS = ""

# Фільтри тексту (чорний список, короткий шум, алиаси, шаблони) живуть у SQLite й
# редагуються в панелі; початкові значення для нової бази — shared/default_text_lists.txt.

# Локальний перевірочний корпус: WAV + тексти + метрики, без Telegram.
RECORDINGS_DIR = place(BASE_DIR, ".local-recordings")
RECORDINGS_RETENTION_DAYS = 7
RECORDINGS_LOW_RMS_RETENTION_SECONDS = 60 * 60
RECORDINGS_MAX_GB = 5   # обсяг аудіоархіву; змінюється в панелі
RECORDINGS_MAX_BYTES = int(RECORDINGS_MAX_GB * 1024 ** 3)
