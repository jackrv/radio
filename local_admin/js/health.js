// Стан системи одним списком: шапка показує підсумок («Усе гаразд» / «Потребує уваги: N»), «Огляд» — самі пункти.
// Лише те, з чим можна щось зробити; пауза приймача — не проблема, а стан.
import { html } from "./lib.js";
import { link, useResource } from "./store.js";
import { navigate } from "./router.js";
import { ago, now } from "./format.js";

const OVERVIEW = "/api/overview";
const ORDER = { bad: 0, warn: 1 };

// Пункти: { key, label, value, tone: "bad" | "warn", title, go }.
// «1 крок», «3 кроки», «5 кроків».
function steps(n) {
  const m10 = n % 10, m100 = n % 100;
  return `${n} ${m10 === 1 && m100 !== 11 ? "крок" : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? "кроки" : "кроків"}`;
}

const missing = s => s.state === "todo" && !s.optional;
export function healthItems(data, problem, setup = null) {
  const items = [];
  if (!problem.ok && !problem.status) items.push({ key: "link", label: "Зв’язок із панеллю", value: "немає, повторюю…", tone: "bad",
    title: `Панель не відповідає: сон комп’ютера, мережа чи перезапуск служб. Повтор — автоматично.\n${problem.message}` });
  else if (!problem.ok && [401, 403].includes(problem.status)) items.push({ key: "session", label: "Вхід у панель", value: "оновіть сторінку", tone: "warn",
    title: "Сесія панелі завершилась (панель, імовірно, перезапускали).", go: () => location.reload() });
  else if (!problem.ok) items.push({ key: "request", label: "Частина даних", value: "не оновлюється", tone: "warn",
    title: `Сервер відповів ${problem.status} на ${problem.path}. Решта панелі й приймач можуть працювати.\n${problem.message}` });
  // Лише на Pi: на Mac бота немає, тож крок Telegram там завжди «потрібно».
  const todo = setup?.platform?.startsWith("linux") ? setup.steps.filter(missing).length : 0;
  if (todo) items.push({ key: "setup", label: "Система", value: `не налаштовано ${steps(todo)}`, tone: "warn",
    title: setup.steps.filter(missing).map(s => `• ${s.title}: ${s.summary}`).join("\n"), go: () => navigate("setup") });
  if (!data) return items;
  const state = data.receiver, d = data.diagnostics || {}, g = d.gauges || {};
  const age = d.updated_at ? now() - d.updated_at : null;
  const running = state === "listening" || state === "paused";
  const fresh = age !== null && age <= 120 && running;
  if (state === "stopped" || state === "offline") items.push({ key: "receiver", label: "Приймач", value: "не працює", tone: "bad",
    title: "Ефір не слухається. Запуск: ./r345 up (під systemd служби стартують самі). Подробиці — «Служби».", go: () => navigate("system") });
  const asr = !fresh ? "ok" : g["asr.health"] || (g["workers.transcriber_alive"] === false ? "failing" : "ok");
  if (asr !== "ok") items.push({ key: "asr", label: "Розпізнавання", value: { stuck: "зависло", failing: "з помилками" }[asr] || asr, tone: "bad",
    title: "Фрази записуються, але текст із них не виходить.", go: () => navigate("system", { anchor: "workers" }) });
  if (running && age !== null && age > 120) items.push({ key: "metrics", label: "Стан приймача", value: `не оновлювався ${ago(age)}`, tone: "warn",
    title: "Приймач працює, але його звіт про стан застарів понад 2 хв.", go: () => navigate("sessions") });
  const sync = data.telegram_sync || {};
  if (fresh && g["workers.telegram_alive"] === false) items.push({ key: "telegram", label: "Telegram", value: "відправку зупинено", tone: "bad", go: () => navigate("telegram") });
  else if (sync.exhausted) items.push({ key: "telegram", label: "Telegram", value: `не дійшло правок: ${sync.exhausted}`, tone: "bad",
    title: "Виправлення тексту не вдалося надіслати після всіх спроб.", go: () => navigate("telegram") });
  const backup = data.backups?.[0], backupAge = backup ? now() - backup.created : null;
  if (backupAge === null || backupAge > 30 * 3600) items.push({ key: "backup", label: "Резервна копія бази",
    value: backupAge === null ? "ще не робилась" : `остання ${ago(backupAge)} тому`, tone: backupAge === null ? "bad" : "warn", go: () => navigate("backups") });
  return items.sort((a, b) => ORDER[a.tone] - ORDER[b.tone]);
}

export function useHealth() {
  const r = useResource(OVERVIEW, 10000);
  const setup = useResource("/api/setup", 60000);   // кроки майстра перевіряють мережу й git — не частіше разу на хвилину
  return { items: healthItems(r.data.value, link.value, setup.data.value), data: r.data.value, resource: r };
}

// Шапка: одна плашка. Клік — до списку на «Огляді».
export function StatusPill() {
  const { items, data, resource } = useHealth();
  const state = data?.receiver, worst = items[0]?.tone;
  const tone = worst || (state === "paused" ? "warn" : data ? "ok" : "");
  const text = items.length ? (items.length === 1 ? `${items[0].label}: ${items[0].value}` : `Потребує уваги: ${items.length}`)
    : !data ? "Перевіряю…" : state === "paused" ? "На паузі" : "Усе гаразд";
  const title = items.length ? items.map(i => `• ${i.label}: ${i.value}`).join("\n") + "\nКлік — подробиці на «Огляді»"
    : state === "paused" ? "Приймач на паузі: ефір не слухається, доки пауза не скінчиться" : "Приймач слухає ефір, проблем немає";
  const loadedAt = resource.loadedAt.value, failed = Boolean(resource.error.value);
  return html`<button type="button" class=${`air-button status-pill ${tone}${failed ? " failed" : ""}`} title=${title}
    onClick=${() => navigate("overview", { anchor: "health" })}>
    <span class="air-dot" aria-hidden="true"></span><span class="air-label">${text}</span>
    <i class="air-tick" key=${loadedAt} aria-hidden="true"></i>
  </button>`;
}
