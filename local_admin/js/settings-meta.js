// Параметри «Порогів»: підписи, розділи в порядку обробки фрази, повзунки, зв'язок із фільтрами.
// Звідси ж — записи загального пошуку, щоб кожен параметр знаходився за назвою.
// "restart" — /api/settings (діє після перезапуску приймача), "runtime" — /api/runtime-settings (за кілька секунд).
// Підписи — що параметр робить, людською мовою; технічна назва й пояснення — у підказці (HELP) під курсором.
export const RESTART_LABELS = { VAD_LEVEL: "Суворість відбору мови (0–3)",
  SILENCE_END_MS: "Скільки тиші завершує фразу, мс", MIN_SPEECH_MS: "Найкоротша фраза, мс", MAX_SEGMENT_S: "Найдовша фраза, с" };
export const RUNTIME_LABELS = {
  COOLDOWN_S: "Однакове повідомлення — не частіше ніж раз на, с",
  LOG_CALLSIGNS_ONLY: "Подія навіть із самими позивними, без команд",
  PHRASE_FRESH_S: "Запізнілі фрази (старші за N с) — лише в архів",
  GARBAGE_MIN_WORDS: "Довгий беззмістовний текст: перевіряти фрази від N слів",
  GARBAGE_MIN_UNIQUE_RATIO: "…різних слів не менше за частку (0–1)",
  GARBAGE_MAX_WORDS_PER_S: "…слів за секунду не більше",
  GARBAGE_EXTRA_WORDS: "…запас слів понад цю норму",
  LOW_CONFIDENCE_MAX_WORDS: "Коротка фраза, у якій Whisper не впевнений: до N слів (0 — вимкнено)",
  LOW_CONFIDENCE_LOGPROB: "…якщо впевненість нижча за",
  REJECT_BARE_CALLSIGN: "Відкидати фразу з одного позивного без номера й команди",
  LIVE_MIN_RMS: "«Наживо» на iPhone: тиша, доки звук тихіший за (0 — вимкнено)",
  MIN_RMS: "Надто тихе не розпізнавати: поріг гучності (0 — вимкнено)",
  WHISPER_COMPRESSION_LIMIT: "Відкидати зациклений текст: поріг повторів (0 — вимкнено)",
  WHISPER_NO_SPEECH_PROB: "Відкидати шматок, який Whisper вважає тишею: поріг (0 — вимкнено)",
  WHISPER_NO_SPEECH_LOGPROB: "…і впевненість нижча за",
  TELEGRAM_AUTO_DELETE_HOURS: "Автовидалення копій Telegram, год (0 — вимкнено)",
  TEXT_FIX_DOUBLE_OVER: "«прийом, прийом» → «прийнято, прийом»",
  TEXT_FIX_JOIN_NUMBERS: "Розірваний номер позивного разом: «Клен, 700, 73» → «Клен 773»",
  TEXT_FIX_I_BEFORE_CALLSIGN: "«і» перед позивним → «я»: «Клен 700 і Клен 708»",
  SIGNAL_PTT_TEXT: "Тангента (власна передача) — текст запису",
  SIGNAL_ALERT_TEXT: "Нове повідомлення на рації — текст запису",
  SIGNAL_DENIED_TEXT: "Відмова в передачі — текст запису",
  SELECTION_TERMS: "Фрази вибірки на телефонах",
  RADIO_SIGNALS: "Розпізнавати сигнали рації (тангента, повідомлення)",
  RECORDINGS_RETENTION_DAYS: "Зберігати аудіоархів, днів",
  RECORDINGS_MAX_GB: "Найбільший обсяг аудіоархіву, ГБ",
  DAILY_CODES_CHANGE_HOUR: "Коди доби змінюються о, год",
  RADIO_STREAM_MODE: "Текст фраз на телефоні «Наживо»",
  RADIO_STREAM_TRANSMIT: "Передача з телефону (PTT)",
  RADIO345_NGROK_URL: "Домен ngrok для Mini App (https://…)",
  RADIO_CAPTURE_PROFILE: "Профіль каналу запису (порожньо — назва входу)",
  RADIO_PTT: "Ключ передачі рації (PTT)",
  RADIO_PTT_LEAD_MS: "Від натискання ключа до звуку, мс",
  RADIO_PTT_TAIL_MS: "Ключ тримається після звуку, мс",
  RADIO345_ANDROID_URL: "Публічна адреса API для Android (https://…)",
  RADIO345_ANDROID_CERT_SHA256: "Відбиток підпису застосунку (SHA-256)",
  RADIO345_ANDROID_OAUTH_ID: "Google OAuth: ідентифікатор клієнта",
  RADIO345_ANDROID_OAUTH_SECRET: "Google OAuth: секрет клієнта",
};
// Старі назви — щоб пошук і звичка знаходили параметр і після перейменування.
const FORMER = { VAD_LEVEL: "рівень vad", SILENCE_END_MS: "тиша до завершення", MIN_SPEECH_MS: "мінімальне мовлення",
  MAX_SEGMENT_S: "максимальний сегмент", MIN_RMS: "тихіше за цей рівень rms" };
export const HELP = {
  VAD_LEVEL: "Як суворо приймач відрізняє голос від шуму. Вище — менше шуму в записах, але тихі слова можуть загубитися. VAD_LEVEL.",
  SILENCE_END_MS: "Коротше — передача ріжеться на паузах; довше — кілька передач зливаються в одну. SILENCE_END_MS.",
  MIN_SPEECH_MS: "Коротші звуки (клацання, писк) не стають фразою. MIN_SPEECH_MS.",
  MAX_SEGMENT_S: "Довша передача ділиться на частини. MAX_SEGMENT_S.",
  MIN_RMS: "Записи тихіші за цей рівень (RMS) лишаються в архіві без тексту: Whisper на тиші вигадує. MIN_RMS.",
  LIVE_MIN_RMS: "Канал «Наживо» мовчить, поки звук тихіший за цей рівень (RMS). LIVE_MIN_RMS.",
  COOLDOWN_S: "Щоб те саме повідомлення не приходило двічі поспіль. COOLDOWN_S.",
  LOG_CALLSIGNS_ONLY: "Інакше подією стає лише фраза з командою. LOG_CALLSIGNS_ONLY.",
  PHRASE_FRESH_S: "Якщо розпізнавання запізнилось — фраза йде в архів без події й Telegram, щоб не слати застаріле. PHRASE_FRESH_S.",
  GARBAGE_MIN_WORDS: "Whisper інколи «вигадує» довгий текст на шумі; такі фрази перевіряються на повтори й темп. GARBAGE_MIN_WORDS.",
  LOW_CONFIDENCE_MAX_WORDS: "Коротку фразу, у якій Whisper сам не впевнений, відкинуто. LOW_CONFIDENCE_MAX_WORDS (avg_logprob).",
  LOW_CONFIDENCE_LOGPROB: "Середня впевненість Whisper (avg_logprob): ближче до 0 — упевненіше. LOW_CONFIDENCE_LOGPROB.",
  REJECT_BARE_CALLSIGN: "Одиночний позивний частіше випадковий, ніж справжня передача. REJECT_BARE_CALLSIGN.",
  WHISPER_COMPRESSION_LIMIT: "Ступінь стиснення тексту: високий — текст повторює сам себе. WHISPER_COMPRESSION_LIMIT.",
  WHISPER_NO_SPEECH_PROB: "Імовірність «тут тиша» від Whisper (no_speech_prob). WHISPER_NO_SPEECH_PROB.",
  WHISPER_NO_SPEECH_LOGPROB: "Разом із попереднім: шматок відкидається, лише якщо й упевненість низька. WHISPER_NO_SPEECH_LOGPROB.",
  RADIO_SIGNALS: "Писк тангенти й сигнал повідомлення стають окремими записами з текстом нижче; вимкнено — лише звук в архіві. RADIO_SIGNALS.",
  SELECTION_TERMS: "Позивні для сторінки «Вибірка» на телефонах, через кому (до 30). У строці — позивний із числами після нього; сигнали рації показуються завжди своїм текстом. SELECTION_TERMS.",
  RECORDINGS_RETENTION_DAYS: "Старіші записи видаляються під час очищення; розмічене й відкладене — за правилами «Сховища». RECORDINGS_RETENTION_DAYS.",
  RECORDINGS_MAX_GB: "Понад цей обсяг найстаріші записи видаляються першими. Перевірте вільне місце на карті. RECORDINGS_MAX_GB.",
  DAILY_CODES_CHANGE_HOUR: "Межа доби для кодів, за місцевим часом: коди «доби Д» діють з Д−1 о цій годині. DAILY_CODES_CHANGE_HOUR.",
  RADIO_STREAM_MODE: "Які фрази бачить телефон: усі, зі списку спостереження («список») чи лише з командами — як особисті режими Telegram. RADIO_STREAM_MODE.",
  RADIO_STREAM_TRANSMIT: "Дозволити передачу голосу з iPhone/Android у рацію. RADIO_STREAM_TRANSMIT.",
  RADIO_CAPTURE_PROFILE: "Мітка звуку в архіві (напр. pi-cable): записи з різним звуком не змішуються в статистиці й навчанні. RADIO_CAPTURE_PROFILE.",
  RADIO_PTT: "none — без ключа; gpio:17 чи gpio:gpiochip0:17 — лінія GPIO Pi (лише через оптопару); serial:/dev/ttyUSB0:rts — USB-serial. RADIO_PTT.",
  RADIO345_ANDROID_URL: "Адреса, за якою Android відкриває /android/connect. Порожньо — Android вимкнено. RADIO345_ANDROID_URL.",
  RADIO345_ANDROID_CERT_SHA256: "SHA-256 підпису APK: 32 пари шістнадцяткових цифр через двокрапку. RADIO345_ANDROID_CERT_SHA256.",
  RADIO345_ANDROID_OAUTH_SECRET: "Показується лише «задано»: щоб замінити, впишіть новий. RADIO345_ANDROID_OAUTH_SECRET.",
  RADIO345_NGROK_URL: "Постійний домен ngrok, через який Telegram відкриває Mini App. Порожньо — тунель Mini App не запуститься. RADIO345_NGROK_URL.",
};
export const SECTIONS = [
  { id: "sound", icon: "wave", title: "Звук і нарізка на фрази", about: "Що вважати фразою — ще до розпізнавання. Наведіть на назву — пояснення.", fields: [
    ["restart", "VAD_LEVEL"], ["restart", "SILENCE_END_MS"], ["restart", "MIN_SPEECH_MS"], ["restart", "MAX_SEGMENT_S"],
    ["runtime", "MIN_RMS"], ["runtime", "LIVE_MIN_RMS"], ["runtime", "RADIO_CAPTURE_PROFILE"]] },
  { id: "signals", icon: "node", title: "Сигнали рації", about: "Писк тангенти й сигнал повідомлення: окремий запис без Whisper із цим текстом. Порожньо — лише в архів.", fields: [
    ["runtime", "RADIO_SIGNALS"], ["runtime", "SIGNAL_PTT_TEXT"], ["runtime", "SIGNAL_ALERT_TEXT"], ["runtime", "SIGNAL_DENIED_TEXT"], ["runtime", "SELECTION_TERMS"]] },
  { id: "whisper", icon: "asr", title: "Розпізнавання (Whisper)", about: "Шматки відповіді, що відкидаються мовчки. Підказку tiny складає сама — з кодів доби.", fields: [
    ["runtime", "WHISPER_COMPRESSION_LIMIT"], ["runtime", "WHISPER_NO_SPEECH_PROB"], ["runtime", "WHISPER_NO_SPEECH_LOGPROB"]] },
  { id: "filters", icon: "check", title: "Відсів тексту", about: "Що відкидається після Whisper.", link: ["texts", "Списки фраз →"],
    filters: ["blacklist", "short_garbage"], fields: [
    ["runtime", "GARBAGE_MIN_WORDS"], ["runtime", "GARBAGE_MIN_UNIQUE_RATIO"], ["runtime", "GARBAGE_MAX_WORDS_PER_S"],
    ["runtime", "GARBAGE_EXTRA_WORDS"], ["runtime", "LOW_CONFIDENCE_MAX_WORDS"], ["runtime", "LOW_CONFIDENCE_LOGPROB"],
    ["runtime", "REJECT_BARE_CALLSIGN"]] },
  { id: "fixes", icon: "code", title: "Виправлення тексту", about: "Після словника: правлять написання, нічого не відкидають. Сирий текст Whisper лишається в архіві.",
    link: ["texts", "Шаблони фраз →"], fields: [
    ["runtime", "TEXT_FIX_I_BEFORE_CALLSIGN"], ["runtime", "TEXT_FIX_JOIN_NUMBERS"],
    ["runtime", "TEXT_FIX_DOUBLE_OVER"]] },
  { id: "services", icon: "disk", title: "Архів, коди й телефони", about: "Не розпізнавання: скільки зберігати, коли змінюються коди, що бачить телефон і Mini App.", fields: [
    ["runtime", "RECORDINGS_RETENTION_DAYS"], ["runtime", "RECORDINGS_MAX_GB"], ["runtime", "DAILY_CODES_CHANGE_HOUR"],
    ["runtime", "RADIO_STREAM_MODE"], ["runtime", "RADIO_STREAM_TRANSMIT"], ["runtime", "RADIO_PTT"],
    ["runtime", "RADIO_PTT_LEAD_MS"], ["runtime", "RADIO_PTT_TAIL_MS"], ["runtime", "RADIO345_NGROK_URL"]] },
  { id: "android", icon: "network", title: "Android", about: "Підключення Android до ефіру через вхід Google (docs/android-radio.md). Діє після перезапуску API.", fields: [
    ["runtime", "RADIO345_ANDROID_URL"], ["runtime", "RADIO345_ANDROID_CERT_SHA256"],
    ["runtime", "RADIO345_ANDROID_OAUTH_ID"], ["runtime", "RADIO345_ANDROID_OAUTH_SECRET"]] },
  { id: "events", icon: "telegram", title: "Події й сповіщення", about: "Коли фраза стає подією й повідомленням.", fields: [
    ["runtime", "COOLDOWN_S"], ["runtime", "LOG_CALLSIGNS_ONLY"], ["runtime", "PHRASE_FRESH_S"]] },
];
// Має своє місце: «Служби → Telegram» поруч зі станом відправки; звук — «Служби → Стан → Звук» зі списком пристроїв.
export const ELSEWHERE = new Set(["TELEGRAM_AUTO_DELETE_HOURS", "RADIO_INPUT_DEVICE", "RADIO_OUTPUT_DEVICE", "RADIO_HIGHPASS"]);
export const CHOICES = { off: "вимкнено", all: "усі", watch: "список", commands: "команди" };
// Зручний діапазон повзунка: [мін, макс, крок]. Поле числа поруч приймає й значення поза ним (у межах limits).
export const SLIDERS = {
  VAD_LEVEL: [0, 3, 1], SILENCE_END_MS: [200, 2000, 50], MIN_SPEECH_MS: [100, 2000, 50], MAX_SEGMENT_S: [5, 30, 1],
  MIN_RMS: [0, 0.06, 0.001], LIVE_MIN_RMS: [0, 0.06, 0.001],
  WHISPER_COMPRESSION_LIMIT: [0, 6, 0.1], WHISPER_NO_SPEECH_PROB: [0, 1, 0.05], WHISPER_NO_SPEECH_LOGPROB: [-3, 0, 0.05],
  GARBAGE_MIN_WORDS: [4, 60, 1], GARBAGE_MIN_UNIQUE_RATIO: [0, 1, 0.05], GARBAGE_MAX_WORDS_PER_S: [1, 15, 0.5],
  GARBAGE_EXTRA_WORDS: [0, 20, 1], LOW_CONFIDENCE_MAX_WORDS: [0, 10, 1], LOW_CONFIDENCE_LOGPROB: [-3, 0, 0.05],
  COOLDOWN_S: [0, 120, 1], PHRASE_FRESH_S: [30, 3600, 30],
};
// Який фільтр (статус у lab.analysis filters) керується полем — поруч його цифри й вердикт.
export const FILTER_OF = { MIN_RMS: "low_rms", GARBAGE_MIN_WORDS: "garbage",
  LOW_CONFIDENCE_MAX_WORDS: "low_confidence", REJECT_BARE_CALLSIGN: "bare_callsign",
  WHISPER_COMPRESSION_LIMIT: "segment_loop", WHISPER_NO_SPEECH_PROB: "segment_silence" };

export const labelOf = (source, key) => (source === "runtime" ? RUNTIME_LABELS[key] : RESTART_LABELS[key]) || key;
export const fieldId = key => `set-${key}`;

// Записи загального пошуку: кожен відомий параметр веде до свого поля.
export const SETTINGS_ENTRIES = SECTIONS.flatMap(section => section.fields.map(([source, key]) => ({
  title: labelOf(source, key).replace(/^…/, ""), view: "settings", anchor: fieldId(key),
  path: `Налаштування → ${section.title}`, keywords: `${key} ${FORMER[key] || ""} ${section.title} поріг параметр`,
})));
