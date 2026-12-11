// Назви ролей, режимів сповіщень і дій — спільні для «Користувачів», «Активності» й «Mini App».
export const ROLES = { admin: "Адміністратор", editor: "Редактор", viewer: "Спостерігач" };
export const MODES = { all: "усі фрази", watch: "спостереження", commands: "команди й позивні", off: "вимкнено" };
export const ACTIONS = {
  archive_review: "Розмітка аудіоархіву", open: "Відкрито Mini App", correction: "Правка тексту", learning: "Рішення щодо навчання",
  mode: "Режим сповіщень", receiver: "Керування приймачем", dictionary: "Словник",
  rule: "Правило слів", rule_approval: "Дозвіл правила", user: "Зміна користувача",
  settings: "Налаштування розпізнавання", sample: "Зразок сигналу",
  delete: "Видалено повідомлення в себе", hide: "Приховано фразу для всіх",
  recall: "Видалено в Telegram у всіх (панель)", panel: "Дія в локальній панелі",
};
const DECISIONS = { confirmed: "навчати", rejected: "не навчати", pending: "без рішення" };

export function actionDetails(item) {
  const d = item.details || {};
  switch (item.action) {
    case "archive_review": return `Розмітка: ${d.label}; символів: ${d.characters}${d.event_sync ? `; подія: ${d.event_sync}` : ""}`;
    case "panel": return Object.entries(d).map(([key, value]) => `${key}: ${typeof value === "object" ? JSON.stringify(value) : value}`).join(" · ");
    case "correction": return d.changed ? `«${d.from}» → «${d.to}»` : "текст не змінено";
    case "learning": return `«${d.original}» → «${d.corrected}»: ${DECISIONS[d.decision] || d.decision}`;
    case "mode": return d.via === "bot" ? "командою в боті" : "у Mini App";
    case "receiver": return d.minutes ? `пауза на ${d.minutes} хв` : "приймання відновлено";
    case "dictionary": return `діючих рядків: ${d.lines}`;
    case "rule": return d.disabled ? "вимкнено" : "увімкнено";
    case "rule_approval": return d.approved ? "дозволено" : "дозвіл знято";
    case "user": return [d.role && ROLES[d.role], d.enabled === false ? "вимкнено" : "", d.notify_mode && MODES[d.notify_mode]].filter(Boolean).join(" · ");
    default: return "";
  }
}
