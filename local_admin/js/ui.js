// Спільні елементи сторінок. Стиль — як в аудіоархіві: темні поверхні, лайм — акцент, а не заливка.
import { html, signal, useEffect, useRef, useState } from "./lib.js";
import { resource } from "./store.js";

// ---------- Повідомлення: спливають на кілька секунд ----------
export const toast = signal({ text: "", id: 0 });
export function note(text) { toast.value = { text: String(text), id: toast.peek().id + 1 }; }

export function Toast() {
  const { text, id } = toast.value;
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!text) return;
    setShown(true);
    const timer = setTimeout(() => setShown(false), Math.min(9000, 3500 + text.length * 40));
    return () => clearTimeout(timer);
  }, [id]);
  return html`<p class=${`toast${shown ? " show" : ""}`} role="status">${text}</p>`;
}

// ---------- Блоки ----------
// Картка розділу: заголовок, дії праворуч, вміст. id — ціль для пошуку й посилань.
export function Panel({ id, title, actions, class: cls = "", children, level = 2 }) {
  const Heading = `h${level}`;
  return html`<article id=${id} class=${`panel ${cls}`}>
    ${(title || actions) && html`<div class="panel-head">
      ${title && html`<${Heading}>${title}</${Heading}>`}
      ${actions && html`<div class="panel-actions">${actions}</div>`}
    </div>`}
    ${children}
  </article>`;
}

// Плитка з числом: tone = ok | warn | bad; main — головна (лаймова).
export function StatTile({ label, value, extra, tone = "", main = false, bar = null, onClick, title }) {
  const cls = `stat-tile${main ? " lead" : ""}${tone ? ` ${tone}` : ""}${onClick ? " clickable" : ""}`;
  const body = html`
    <span class="stat-label">${label}</span>
    <b class="stat-value">${value ?? "—"}</b>
    ${extra && html`<span class="stat-extra">${extra}</span>`}
    ${typeof bar === "number" && html`<span class="stat-bar"><i style=${{ width: `${Math.max(0, Math.min(100, bar * 100))}%` }}></i></span>`}`;
  return onClick
    ? html`<button type="button" class=${cls} title=${title} onClick=${onClick}>${body}</button>`
    : html`<div class=${cls} title=${title}>${body}</div>`;
}

export const Pill = ({ tone = "", title, children }) => html`<span class=${`pill ${tone}`} title=${title}>${children}</span>`;

// Пари «назва — значення»: [[назва, значення, tone]], tone = ok | warn | bad.
export const KV = ({ rows }) => html`<div class="kv">${rows.filter(Boolean).map(([key, value, tone]) => html`
  <span key=${`k${key}`}>${key}</span><span key=${`v${key}`} class=${tone ? `${tone}-text` : ""}>${value}</span>`)}</div>`;

// Рядок стану з дією праворуч: tone = new | warn | busy.
export const StateRow = ({ title, text, tone = "", children }) => html`<div class=${`state-row ${tone}`}>
  <span class="state-name">${title}</span><span class="muted small">${text}</span><span class="state-action">${children}</span></div>`;

// Шкала з підписом: value / max, tone = "" | warn | bad.
export const Meter = ({ label, text, share, tone = "", title }) => html`<div class=${`meter ${tone}`} title=${title}>
  <div class="meter-head"><span class="eyebrow">${label}</span><b>${text}</b></div>
  <div class="meter-track"><i style=${{ width: `${Math.max(0, Math.min(100, (share || 0) * 100))}%` }}></i></div>
</div>`;

export const Dot = ({ tone = "" }) => html`<span class=${`dot ${tone}`} aria-hidden="true"></span>`;
export const Chip = ({ tone = "", mono = false, title, children }) => html`<span class=${`chip ${tone}${mono ? " mono" : ""}`} title=${title}>${children}</span>`;

// Рядок переліку: значок, назва з поясненням, праворуч — стан і дії. tone фарбує смугу ліворуч.
export const Row = ({ tone = "", icon, title, text, children, class: cls = "" }) => html`<div class=${`row ${tone} ${cls}`}>
  ${icon ? html`<span class="row-icon">${icon}</span>` : html`<span></span>`}
  <span class="row-main"><b>${title}</b>${text && html`<span>${text}</span>`}</span>
  <span class="row-side">${children}</span>
</div>`;

export const Empty = ({ children }) => html`<p class="empty">${children}</p>`;

// ---------- Стани завантаження: однакові на всіх сторінках ----------
// Поки даних немає — сірі смужки (форма майбутнього вмісту, без «Завантаження…»); помилка — що сталося й «Спробувати ще раз».
export const Loading = ({ lines = 3 }) => html`<div class="skeleton" role="status" aria-label="Завантаження">
  ${Array.from({ length: lines }, (_, i) => html`<i key=${i} style=${{ width: `${[92, 76, 84, 60, 70][i % 5]}%` }}></i>`)}</div>`;
export function Failed({ error, retry }) {
  const offline = !error?.status;
  return html`<div class="load-failed" role="alert">
    <b>${offline ? "Немає зв’язку з панеллю" : "Дані не завантажились"}</b>
    <span class="muted small">${offline ? "Повторюю автоматично — або спробуйте зараз." : error.message}</span>
    ${retry && html`<button type="button" class="ghost small-button" onClick=${retry}>Спробувати ще раз</button>`}
  </div>`;
}
// Для ресурсу store.js за адресою: помилка — Failed, інакше — Loading.
export function Pending({ path, lines }) {
  const r = path ? resource(path) : null, error = r?.error.value;
  return error ? html`<${Failed} error=${error} retry=${() => r.load().catch(() => {})} />` : html`<${Loading} lines=${lines} />`;
}

// ---------- Кнопки ----------
// Дія з сервером: кнопка неактивна, доки триває запит; помилка — у повідомленні.
export function ActionButton({ onClick, busyText, class: cls = "", children, ...rest }) {
  const [busy, setBusy] = useState(false);
  async function run(event) {
    if (busy) return;
    setBusy(true);
    try { await onClick(event); } catch (error) { note(error.message); } finally { setBusy(false); }
  }
  return html`<button ...${rest} type="button" class=${cls} disabled=${busy || rest.disabled} aria-busy=${busy}
    onClick=${run}>${busy && busyText ? busyText : children}</button>`;
}

// Замість спливного вікна: перше натискання питає в самій кнопці, друге — виконує; за 4 с питання зникає.
// Стан живе в компоненті, тож оновлення сторінки за таймером його не скидає.
export function ArmedButton({ question = "Точно? Ще раз", onConfirm, busyText, class: cls = "ghost", children, ...rest }) {
  const [armed, setArmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const timer = useRef(0);
  useEffect(() => () => clearTimeout(timer.current), []);
  async function click() {
    if (busy) return;
    if (!armed) {
      setArmed(true);
      timer.current = setTimeout(() => setArmed(false), 4000);
      return;
    }
    clearTimeout(timer.current);
    setArmed(false);
    setBusy(true);
    try { await onConfirm(); } catch (error) { note(error.message); } finally { setBusy(false); }
  }
  return html`<button ...${rest} type="button" class=${`${cls}${armed ? " armed" : ""}`}
    disabled=${busy || rest.disabled} aria-busy=${busy} onClick=${click}>${busy && busyText ? busyText : armed ? question : children}</button>`;
}

// ---------- Копіювання ----------
// navigator.clipboard є лише на https і localhost; панель Pi — http-адреса Tailscale.
export async function copyText(value) {
  if (navigator.clipboard?.writeText) { try { await navigator.clipboard.writeText(value); return; } catch (_) { /* далі — звичайне */ } }
  const area = document.createElement("textarea"), focused = document.activeElement;
  area.value = value; area.readOnly = true; area.style.cssText = "position:fixed;top:0;left:0;opacity:0";
  document.body.append(area); area.select();
  const copied = document.execCommand("copy");
  area.remove(); focused?.focus?.({ preventScroll: true });
  if (!copied) throw new Error("copy");
}

// ---------- Підсвітка цілі пошуку ----------
export function flash(element) {
  element.scrollIntoView({ block: "center", behavior: "smooth" });
  element.classList.remove("flash");
  void element.offsetWidth;   // перезапуск CSS-анімації
  element.classList.add("flash");
  if (element.matches("input, select, textarea, button")) element.focus({ preventScroll: true });
}
