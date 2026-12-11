// «Люди → Активність»: людина плашкою, короткі факти рядком, дії — фільтрами з лічильниками й таблицею.
// Вибрана людина запам’ятовується в цьому браузері (той самий ключ, що й у старій панелі).
import { html, useEffect, useState } from "../lib.js";
import { useResource } from "../store.js";
import { navigate } from "../router.js";
import { stamp } from "../format.js";
import { ACTIONS, MODES, ROLES, actionDetails } from "../people.js";
import { Loading, Failed } from "../ui.js";

const KEY = "radio345.activityUser";
const MAIN = ["open", "correction", "learning"];
const FILTERS = [["all", "Усі", () => true], ["correction", "Правки тексту", i => i.action === "correction"],
  ["learning", "Навчання", i => i.action === "learning"], ["open", "Відкриття Mini App", i => i.action === "open"],
  ["other", "Інші дії", i => !MAIN.includes(i.action)]];
const remembered = () => { try { return localStorage.getItem(KEY) || ""; } catch (_) { return ""; } };
const remember = id => { try { id ? localStorage.setItem(KEY, id) : localStorage.removeItem(KEY); } catch (_) { /* сесія */ } };
const when = ts => (ts ? stamp(ts) : "—");

function Target({ item }) {
  if (item.action === "archive_review") return html`<button type="button" class="link-button mono" title="Відкрити запис в архіві"
    onClick=${() => navigate("recordings", { params: { q: item.target } })}>${String(item.target).slice(0, 8)}</button>`;
  const event = /^db:(\d+)$/.exec(item.target || "");
  if (event) return html`<button type="button" class="link-button" title="Знайти запис в архіві"
    onClick=${() => navigate("recordings", { params: { q: `№${event[1]}` } })}>№${event[1]}</button>`;
  return item.action === "mode" ? MODES[item.target] || item.target : item.target || "";
}

export default function Activity({ params = {} }) {
  const [user, setUser] = useState(() => params.user || remembered());
  const [filter, setFilter] = useState("all");
  const r = useResource(user ? `/api/activity?user_id=${encodeURIComponent(user)}` : "/api/activity", 30000);
  const result = r.data.value, error = r.error.value;
  // Людини вже немає — перший у списку.
  useEffect(() => { if (user && error?.status === 404) { remember(""); setUser(""); } }, [error, user]);
  useEffect(() => { if (result?.selected) remember(String(result.selected.user_id)); }, [result?.selected?.user_id]);
  if (!result) return error ? html`<${Failed} error=${error} retry=${() => r.load().catch(() => {})} />` : html`<${Loading} lines=${4} />`;
  const s = result.selected;
  const choose = id => { setFilter("all"); setUser(String(id)); };
  const people = html`<div class="list-picker act-people" role="tablist">${result.users.map(u => {
    const on = String(u.user_id) === String(s?.user_id);
    return html`<button type="button" key=${u.user_id} role="tab" aria-selected=${on} class=${`nav-chip${on ? " on" : ""}${u.enabled ? "" : " off"}`}
      title=${`${ROLES[u.role] || u.role}${u.enabled ? "" : " · вимкнений"}`} onClick=${() => choose(u.user_id)}>${u.name || u.user_id}</button>`; })}</div>`;
  if (!s) return html`<div class="activity-page">${people}<p class="muted">Користувачів ще немає.</p></div>`;
  const a = s.actions || {}, w = s.actions_week || {};
  const items = s.items || [];
  const count = key => items.filter(FILTERS.find(f => f[0] === key)[2]).length;
  const shown = items.filter((FILTERS.find(f => f[0] === filter) || FILTERS[0])[2]);
  const byKind = Object.entries(s.delivered?.by_kind || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
  return html`<div class="activity-page">
    ${people}
    <div class="act-facts small">
      <button type="button" class="link-button" title="Змінити роль і доступ" onClick=${() => navigate("users")}>
        <b class=${s.enabled ? "ok" : "bad"}>${ROLES[s.role] || s.role}</b> · ${s.enabled ? "активний" : "вимкнений"}</button>
      <span>доступ з ${s.created_at || "—"}</span>
      <span title="Поточний режим сповіщень">сповіщення: <b>${MODES[s.notify_mode] || s.notify_mode || "—"}</b></span>
      <span title=${byKind || "за весь час"}>доставлено: <b>${s.delivered?.total ?? 0}</b></span>
      <span>активних днів: <b>${s.active_days || 0}</b></span>
      <span>останнє: ${when(s.last_activity)}</span>
      <button type="button" class="link-button" title="Записи архіву з правками цього користувача"
        onClick=${() => navigate("recordings", { params: { kind: `person:${s.user_id}`, period: "" } })}>
        Правки тексту: <b>${a.correction || 0}</b> (зі змінами ${s.corrections_changed || 0}, за 7 днів ${w.correction || 0}) ↗</button>
    </div>
    <div class="act-filters">
    <div class="list-picker" role="tablist">${FILTERS.map(([key, title]) => html`<button type="button" key=${key} role="tab"
      aria-selected=${filter === key} class=${`nav-chip${filter === key ? " on" : ""}`} onClick=${() => setFilter(key)}>${title} <b>${count(key)}</b></button>`)}</div>
      <span class="muted small act-total" title="Усього в журналі за весь час">усього: навчання ${a.learning || 0} · відкриттів ${a.open || 0}${s.first_logged ? ` · журнал з ${when(s.first_logged)}` : ""}</span>
    </div>
    <div class="panel act-table">
      <table class="compact">
        <thead><tr><th>Час</th><th>Дія</th><th>Об’єкт</th><th>Подробиці</th></tr></thead>
        <tbody>
          ${!shown.length && html`<tr><td colspan="4" class="muted">${items.length ? "Таких дій серед останніх немає."
            : "Дій ще не записано. Вони з’являться, щойно користувач відкриє Mini App чи щось змінить."}</td></tr>`}
          ${shown.map((item, i) => html`<tr key=${`${item.ts}-${i}`}>
            <td class="nowrap">${when(item.ts)}</td><td>${ACTIONS[item.action] || item.action}</td>
            <td><${Target} item=${item} /></td><td>${actionDetails(item)}</td></tr>`)}
        </tbody>
      </table>
    </div>
    <p class="muted small act-help">Дії в Mini App і боті записуються з 16.11.2026: раніше база не зберігала, хто саме виправив текст чи змінив налаштування.
      Доставлені сповіщення, роль і режим відомі й за попередній час.</p>
  </div>`;
}
