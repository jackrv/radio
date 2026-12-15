// Структура панелі: розділи → вкладки. Ідентифікатори вкладок — ті самі, що в ?view= старої панелі.
// page — модуль у pages/ (вантажиться, коли вкладку вперше відкрили); keywords — для пошуку.
// Розділи за частотою: щоденна робота вгорі меню, рідке («Обслуговування», service: true) — згорнутою групою знизу.
export const SECTIONS = [
  { id: "overview", title: "Огляд", tabs: [
    { id: "overview", title: "Огляд", page: "overview", keywords: "робочий стіл потребує уваги ефір зараз плитки" },
  ] },
  { id: "archive", title: "Розмітка", tabs: [
    { id: "recordings", title: "Записи", page: "recordings", keywords: "аудіоархів розмітка еталон редактор запис" },
    { id: "mentions", title: "Вибірки", page: "mentions", keywords: "згадки позивні пошук за словом" },
  ] },
  { id: "codes", title: "Коди доби", tabs: [
    { id: "codes", title: "Коди доби", page: "codes", keywords: "код доби" },
  ] },
  { id: "recognition", title: "Словники", tabs: [
    { id: "dictionaries", title: "Словники", page: "dictionaries", keywords: "позивні аліаси назви" },
    { id: "texts", title: "Фільтри тексту", page: "texts", keywords: "чорний список заміни шаблони фраз" },
    { id: "learning", title: "Навчання", page: "learning", keywords: "навчені заміни слів конфлікти" },
  ] },
  { id: "quality", title: "Якість", tabs: [
    { id: "quality", title: "По днях", page: "quality", keywords: "аналіз без правок wer пропущено позивні" },
  ] },
  { id: "people", title: "Люди", service: true, tabs: [
    { id: "users", title: "Користувачі", page: "users", keywords: "доступ ролі tailscale слухачі android" },
    { id: "activity", title: "Активність", page: "activity", keywords: "дії користувачів" },
    { id: "preview", title: "Mini App", page: "preview", keywords: "очима ролі перегляд" },
  ] },
  { id: "services", title: "Служби", service: true, tabs: [
    { id: "system", title: "Стан", page: "system", keywords: "pi пристрій служби моделі whisper оновлення перезапуск зупинка звук" },
    { id: "telegram", title: "Telegram", page: "telegram", keywords: "telegram бот канал повідомлення голосові копії автовидалення черга правок" },
    { id: "flow", title: "Схема", page: "flow", keywords: "рух даних живий стан" },
  ] },
  { id: "data", title: "Дані", service: true, tabs: [
    { id: "backups", title: "Резервні копії", page: "backups", keywords: "копії бази бекап backup відновлення" },
    { id: "storage", title: "Сховище", page: "storage", keywords: "диск очищення цілісність wav видалення" },
    { id: "sessions", title: "Діагностика", page: "sessions", keywords: "історія сесій лічильники json затримки" },
  ] },
  { id: "settings", title: "Налаштування", service: true, tabs: [
    { id: "setup", title: "Система", page: "setup", keywords: "майстер перше ввімкнення wi-fi мережа tailscale код оновлення база drive модель telegram токен mini app звук" },
    { id: "settings", title: "Пороги", page: "settings", keywords: "параметри тиша rms vad позивний фільтр" },
    { id: "checks", title: "Перевірки", page: "checks", keywords: "потребує уваги види перевірок" },
  ] },
  { id: "lab", title: "Лабораторія", service: true, tabs: [
    { id: "experiments", title: "Експерименти", page: "experiments", keywords: "черга тестів прогони рецепти лабораторія" },
  ] },
];

// Нижнє меню телефона; решта — на сторінці «Ще».
export const MOBILE_BAR = ["overview", "archive", "codes", "recognition"];

export const TABS = Object.fromEntries(SECTIONS.flatMap(s => s.tabs.map(t => [t.id, { ...t, section: s }])));
export const SECTION = Object.fromEntries(SECTIONS.map(s => [s.id, s]));

// Старі адреси (?view=…) і закладки ведуть у нові місця.
const OLD_VIEWS = { phrases: "recordings" };
export function viewFromName(name) {
  name = OLD_VIEWS[name] || name;
  if (TABS[name]) return name;
  if (SECTION[name]) return SECTION[name].tabs[0].id;
  if (name === "more") return "more";
  return "overview";
}
