// Параметри «Порогів»: підписи, розділи в порядку обробки фрази, повзунки, зв'язок із фільтрами.
// Звідси ж — записи загального пошуку, щоб кожен параметр знаходився за назвою.
// "restart" — /api/settings (діє після перезапуску приймача), "runtime" — /api/runtime-settings (за кілька секунд).
// Підписи — що параметр робить, людською мовою; технічна назва й пояснення — у підказці (HELP) під курсором.
export const RESTART_LABELS = { USE_LLM: "Додаткова корекція тексту мовною моделлю", VAD_LEVEL: "Суворість відбору мови (0–3)",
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
  DICTIONARY_ECHO_MIN_RUN: "Перелік позивних підряд замість почутого: від N (0 — вимкнено)",
  REJECT_BARE_CALLSIGN: "Відкидати фразу з одного позивного без номера й команди",
  LIVE_MIN_RMS: "«Наживо» на iPhone: тиша, доки звук тихіший за (0 — вимкнено)",
  MIN_RMS: "Надто тихе не розпізнавати: поріг гучності (0 — вимкнено)",
  WHISPER_RETRY_WITHOUT_PROMPT: "Другий шанс: зациклений текст — розпізнати ще раз без підказки",
  WHISPER_PROMPT_DAILY_CODE: "Підказувати Whisper останній код доби",
  WHISPER_COMPRESSION_LIMIT: "Відкидати зациклений текст: поріг повторів (0 — вимкнено)",
  WHISPER_NO_SPEECH_PROB: "Відкидати шматок, який Whisper вважає тишею: поріг (0 — вимкнено)",
  WHISPER_NO_SPEECH_LOGPROB: "…і впевненість нижча за",
  TELEGRAM_AUTO_DELETE_HOURS: "Автовидалення копій Telegram, год (0 — вимкнено)",
  TEXT_FIX_DOUBLE_OVER: "«прийом, прийом» → «прийнято, прийом»",
  TEXT_FIX_CLOSING_TURN: "Кінцеве «прийом» + випадкове слово → «прийнято, прийом»",
  TEXT_FIX_JOIN_NUMBERS: "Розірваний номер позивного разом: «Клен, 700, 73» → «Клен 773»",
  TEXT_FIX_I_BEFORE_CALLSIGN: "«і» перед позивним → «я»: «Клен 700 і Клен 708»",
  SIGNAL_PTT_TEXT: "Тангента (власна передача) — текст запису",
  SIGNAL_ALERT_TEXT: "Нове повідомлення на рації — текст запису",
};
// Старі назви — щоб пошук і звичка знаходили параметр і після перейменування.
const FORMER = { VAD_LEVEL: "рівень vad", SILENCE_END_MS: "тиша до завершення", MIN_SPEECH_MS: "мінімальне мовлення",
  MAX_SEGMENT_S: "максимальний сегмент", USE_LLM: "корекція qwen llm", MIN_RMS: "тихіше за цей рівень rms" };
export const HELP = {
  VAD_LEVEL: "Як суворо приймач відрізняє голос від шуму. Вище — менше шуму в записах, але тихі слова можуть загубитися. VAD_LEVEL.",
  SILENCE_END_MS: "Коротше — передача ріжеться на паузах; довше — кілька передач зливаються в одну. SILENCE_END_MS.",
  MIN_SPEECH_MS: "Коротші звуки (клацання, писк) не стають фразою. MIN_SPEECH_MS.",
  MAX_SEGMENT_S: "Довша передача ділиться на частини. MAX_SEGMENT_S.",
  MIN_RMS: "Записи тихіші за цей рівень (RMS) лишаються в архіві без тексту: Whisper на тиші вигадує. MIN_RMS.",
  LIVE_MIN_RMS: "Канал «Наживо» мовчить, поки звук тихіший за цей рівень (RMS). LIVE_MIN_RMS.",
  USE_LLM: "Qwen після Whisper. Вимкнено 17.11: без покращень, +1,6 с затримки. USE_LLM.",
  COOLDOWN_S: "Щоб те саме повідомлення не приходило двічі поспіль. COOLDOWN_S.",
  LOG_CALLSIGNS_ONLY: "Інакше подією стає лише фраза з командою. LOG_CALLSIGNS_ONLY.",
  PHRASE_FRESH_S: "Якщо розпізнавання запізнилось — фраза йде в архів без події й Telegram, щоб не слати застаріле. PHRASE_FRESH_S.",
  GARBAGE_MIN_WORDS: "Whisper інколи «вигадує» довгий текст на шумі; такі фрази перевіряються на повтори й темп. GARBAGE_MIN_WORDS.",
  LOW_CONFIDENCE_MAX_WORDS: "Коротку фразу, у якій Whisper сам не впевнений, відкинуто. LOW_CONFIDENCE_MAX_WORDS (avg_logprob).",
  LOW_CONFIDENCE_LOGPROB: "Середня впевненість Whisper (avg_logprob): ближче до 0 — упевненіше. LOW_CONFIDENCE_LOGPROB.",
  DICTIONARY_ECHO_MIN_RUN: "Whisper інколи повторює підказку зі словника замість почутого. DICTIONARY_ECHO_MIN_RUN.",
  REJECT_BARE_CALLSIGN: "Одиночний позивний частіше випадковий, ніж справжня передача. REJECT_BARE_CALLSIGN.",
  WHISPER_RETRY_WITHOUT_PROMPT: "Підказка інколи зациклює Whisper; другий прохід без неї повертає текст. WHISPER_RETRY_WITHOUT_PROMPT.",
  WHISPER_PROMPT_DAILY_CODE: "Код доби в підказці допомагає правильно почути номер. WHISPER_PROMPT_DAILY_CODE.",
  WHISPER_COMPRESSION_LIMIT: "Ступінь стиснення тексту: високий — текст повторює сам себе. WHISPER_COMPRESSION_LIMIT.",
  WHISPER_NO_SPEECH_PROB: "Імовірність «тут тиша» від Whisper (no_speech_prob). WHISPER_NO_SPEECH_PROB.",
  WHISPER_NO_SPEECH_LOGPROB: "Разом із попереднім: шматок відкидається, лише якщо й упевненість низька. WHISPER_NO_SPEECH_LOGPROB.",
};
export const SECTIONS = [
  { id: "sound", icon: "wave", title: "Звук і нарізка на фрази", about: "Що вважати фразою — ще до розпізнавання. Наведіть на назву — пояснення.", fields: [
    ["restart", "VAD_LEVEL"], ["restart", "SILENCE_END_MS"], ["restart", "MIN_SPEECH_MS"], ["restart", "MAX_SEGMENT_S"],
    ["runtime", "MIN_RMS"], ["runtime", "LIVE_MIN_RMS"]] },
  { id: "signals", icon: "node", title: "Сигнали рації", about: "Писк тангенти й сигнал повідомлення: окремий запис без Whisper із цим текстом. Порожньо — лише в архів.", fields: [
    ["runtime", "SIGNAL_PTT_TEXT"], ["runtime", "SIGNAL_ALERT_TEXT"]] },
  { id: "whisper", icon: "asr", title: "Розпізнавання (Whisper)", about: "Підказка, другий шанс і шматки відповіді, що відкидаються мовчки.", fields: [
    ["runtime", "WHISPER_RETRY_WITHOUT_PROMPT"], ["runtime", "WHISPER_PROMPT_DAILY_CODE"],
    ["runtime", "WHISPER_COMPRESSION_LIMIT"], ["runtime", "WHISPER_NO_SPEECH_PROB"], ["runtime", "WHISPER_NO_SPEECH_LOGPROB"],
    ["restart", "USE_LLM"]] },
  { id: "filters", icon: "check", title: "Відсів тексту", about: "Що відкидається після Whisper.", link: ["texts", "Списки фраз →"],
    filters: ["blacklist", "short_garbage"], fields: [
    ["runtime", "GARBAGE_MIN_WORDS"], ["runtime", "GARBAGE_MIN_UNIQUE_RATIO"], ["runtime", "GARBAGE_MAX_WORDS_PER_S"],
    ["runtime", "GARBAGE_EXTRA_WORDS"], ["runtime", "LOW_CONFIDENCE_MAX_WORDS"], ["runtime", "LOW_CONFIDENCE_LOGPROB"],
    ["runtime", "DICTIONARY_ECHO_MIN_RUN"], ["runtime", "REJECT_BARE_CALLSIGN"]] },
  { id: "fixes", icon: "code", title: "Виправлення тексту", about: "Після словника: правлять написання, нічого не відкидають. Сирий текст Whisper лишається в архіві.",
    link: ["texts", "Шаблони фраз →"], fields: [
    ["runtime", "TEXT_FIX_I_BEFORE_CALLSIGN"], ["runtime", "TEXT_FIX_JOIN_NUMBERS"],
    ["runtime", "TEXT_FIX_DOUBLE_OVER"], ["runtime", "TEXT_FIX_CLOSING_TURN"]] },
  { id: "events", icon: "telegram", title: "Події й сповіщення", about: "Коли фраза стає подією й повідомленням.", fields: [
    ["runtime", "COOLDOWN_S"], ["runtime", "LOG_CALLSIGNS_ONLY"], ["runtime", "PHRASE_FRESH_S"]] },
];
// Має своє місце: «Служби → Telegram» поруч зі станом відправки.
export const ELSEWHERE = new Set(["TELEGRAM_AUTO_DELETE_HOURS"]);
export const CHOICES = { off: "вимкнено" };
// Зручний діапазон повзунка: [мін, макс, крок]. Поле числа поруч приймає й значення поза ним (у межах limits).
export const SLIDERS = {
  VAD_LEVEL: [0, 3, 1], SILENCE_END_MS: [200, 2000, 50], MIN_SPEECH_MS: [100, 2000, 50], MAX_SEGMENT_S: [5, 30, 1],
  MIN_RMS: [0, 0.06, 0.001], LIVE_MIN_RMS: [0, 0.06, 0.001],
  WHISPER_COMPRESSION_LIMIT: [0, 6, 0.1], WHISPER_NO_SPEECH_PROB: [0, 1, 0.05], WHISPER_NO_SPEECH_LOGPROB: [-3, 0, 0.05],
  GARBAGE_MIN_WORDS: [4, 60, 1], GARBAGE_MIN_UNIQUE_RATIO: [0, 1, 0.05], GARBAGE_MAX_WORDS_PER_S: [1, 15, 0.5],
  GARBAGE_EXTRA_WORDS: [0, 20, 1], LOW_CONFIDENCE_MAX_WORDS: [0, 10, 1], LOW_CONFIDENCE_LOGPROB: [-3, 0, 0.05],
  DICTIONARY_ECHO_MIN_RUN: [0, 10, 1], COOLDOWN_S: [0, 120, 1], PHRASE_FRESH_S: [30, 3600, 30],
};
// Який фільтр (статус у lab.analysis filters) керується полем — поруч його цифри й вердикт.
export const FILTER_OF = { MIN_RMS: "low_rms", GARBAGE_MIN_WORDS: "garbage",
  LOW_CONFIDENCE_MAX_WORDS: "low_confidence", DICTIONARY_ECHO_MIN_RUN: "dictionary_echo", REJECT_BARE_CALLSIGN: "bare_callsign",
  WHISPER_COMPRESSION_LIMIT: "segment_loop", WHISPER_NO_SPEECH_PROB: "segment_silence", WHISPER_RETRY_WITHOUT_PROMPT: "empty_text" };

export const labelOf = (source, key) => (source === "runtime" ? RUNTIME_LABELS[key] : RESTART_LABELS[key]) || key;
export const fieldId = key => `set-${key}`;

// Записи загального пошуку: кожен відомий параметр веде до свого поля.
export const SETTINGS_ENTRIES = SECTIONS.flatMap(section => section.fields.map(([source, key]) => ({
  title: labelOf(source, key).replace(/^…/, ""), view: "settings", anchor: fieldId(key),
  path: `Налаштування → ${section.title}`, keywords: `${key} ${FORMER[key] || ""} ${section.title} поріг параметр`,
})));
