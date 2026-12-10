// Підписи, спільні для кількох сторінок.
export const STATUS = {
  ready: "Розпізнано", ready_fallback: "Розпізнано (резервний текст)",
  short_garbage: "Короткий хибний фрагмент", bare_callsign: "Лише позивний без номера", low_rms: "Тихо (нижче MIN_RMS)", short: "Закоротко (VAD)",
  blacklist: "Чорний список", garbage: "Сміття Whisper", low_confidence: "Низька впевненість", dictionary_echo: "Перелік назв із підказки",
  empty_text: "Порожній текст", whisper_error: "Помилка Whisper", stale: "Після паузи", discarded: "Відкинуто",
  deferred: "Очікує розпізнавання",
};
export const LATENCY = { total_latency_s: "До готового тексту", queue_wait_s: "Очікування в черзі", whisper_s: "Whisper",
  qwen_s: "Qwen", speech_tail_s: "Завершення фрази (VAD)", rtf: "RTF (час / тривалість)" };
// Передача між сторінками: що вставити в редактор, коли він відкриється (пропозиції з «Потребує уваги»).
import { signal } from "./lib.js";
export const handoff = signal(null);
