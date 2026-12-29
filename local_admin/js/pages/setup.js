// «Налаштування → Система»: рядки пристрою (/api/setup); рядок розгортається й дає змінити своє.
// mode="wizard" — майстер, окрема сторінка без меню (?view=wizard, main.js): один крок на екрані, наприкінці — живий ефір.
// mode="setup" — перший крок у домашній мережі до Tailscale (server/setup_mode.py): лише «Під'єднати Pi».
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { put, refresh, resource, useResource } from "../store.js";
import { ActionButton, ArmedButton, Chip, Loading, Meter, Panel, Row, Toast, note } from "../ui.js";
import { Icon } from "../icons.js";
import { route } from "../router.js";
import { AudioSettings, CodeUpdates } from "./system.js";
import { WifiSettings } from "../wifi.js";
import { ModelLibrary } from "../models.js";
import { DriveBackups, DriveConnect } from "../drive.js";
import { withCallsign } from "../lists/lines.js";

const ICONS = { wifi: "network", tailscale: "tunnel", update: "code", database: "data", model: "wave", telegram: "telegram", miniapp: "tunnel", sound: "wave" };
const STATE = {
  done: ["ok", "готово"], todo: ["warn", "потрібно"], skip: ["", "не для цього пристрою"], unknown: ["bad", "невідомо"],
};

// Крок 1, ще в домашній мережі: Tailscale на своєму пристрої → вхід для Pi → посилання на панель із ключем.
// Посилання веде на той самий порт: відкрите через Tailscale, воно просить цей режим поступитися панелі.
function TailscaleLogin() {
  const [t, setT] = useState(null);
  const [handover, setHandover] = useState(false);
  const poll = () => request("/api/setup/tailscale").then(setT, () => {});
  useEffect(() => {
    if (handover) return;
    poll(); const id = setInterval(poll, 3000); return () => clearInterval(id);
  }, [handover]);
  const here = t?.name && [t.name, t.name.split(".")[0]].includes(location.hostname);
  useEffect(() => {
    if (here && location.hash.length > 1 && !handover)
      request("/api/setup/tailscale/done", "POST").then(() => setHandover(true), () => {});
  }, [here, handover]);
  useEffect(() => {          // цей режим відповідає 200; інша відповідь — порт уже в панелі
    if (!handover) return;
    const id = setInterval(() => fetch("/api/setup/tailscale", { cache: "no-store" })
      .then(r => { if (r.status !== 200) location.reload(); }, () => {}), 2000);
    return () => clearInterval(id);
  }, [handover]);
  if (handover) return html`<p>Відкриваю панель… До пів хвилини.</p><${Loading} lines=${2} />`;
  const running = t?.state === "Running";
  const panel = t?.panel_url || (running && t.name ? `http://${t.name}:8766/` : null);
  return html`<p>Tailscale — безплатна приватна мережа ваших пристроїв. Чужі панель не побачать.</p>
    <ol class="wizard-list">
      <li class=${running ? "done" : ""}><b>Встановіть Tailscale на цей пристрій</b> і увійдіть.${" "}
        <a class="button ghost small-button" href="https://tailscale.com/download" target="_blank" rel="noopener">Завантажити</a></li>
      <li class=${running ? "done" : ""}><b>Під'єднайте Pi</b> — тим самим обліковим записом.${" "}
        ${running ? "" : t?.auth_url ? html`<a class="button small-button" href=${t.auth_url} target="_blank" rel="noopener">Увійти в Tailscale</a>`
          : t?.started ? html`<span class="muted">Готую вхід…</span>`
          : html`<${ActionButton} class="small-button" busyText="Готую вхід…" onClick=${() => request("/api/setup/tailscale", "POST").then(setT)}>Під'єднати Pi<//>`}</li>
      <li><b>Відкрийте панель.</b>${" "}
        ${panel ? html`<a class="button small-button" href=${panel}>Відкрити панель</a>` : html`<span class="muted">Кнопка з'явиться тут.</span>`}</li>
    </ol>
    ${t?.error && !running && html`<p class="bad-text small">Pi не під'єдналася: ${t.error}. Спробуйте ще раз; не допомогло — перезавантажте Pi.</p>`}
    ${running && html`<p class="muted small">Не відкривається — увімкніть Tailscale на цьому пристрої.</p>
      <details class="small"><summary class="muted">Панель просить ключ</summary>
        <p>У терміналі: <code>ssh ${"<користувач>"}@${location.hostname} radio345-hub/r345 link</code> — і відкрийте посилання звідти.</p></details>`}`;
}

// Крок Telegram: токен від BotFather → перевірка й збереження на сервері → посилання з одноразовим кодом
// (адміністратором стає лише той, хто прийде за ним).
function TokenForm({ again }) {
  const [token, setToken] = useState("");
  const save = async () => {
    const r = await request("/api/setup/telegram/token", "POST", { token });
    setToken(""); refresh("/api/setup");
    note(r.restarted ? `Бота @${r.username} під'єднано.` : `Бота @${r.username} збережено, але він не запустився: перезавантажте Pi.`);
  };
  return html`${!again && html`<ol class="wizard-list">
      <li>Відкрийте <a href="https://t.me/BotFather" target="_blank" rel="noopener"><b>@BotFather</b></a> і надішліть <code>/newbot</code>.</li>
      <li>Придумайте назву, потім ім'я, що закінчується на <code>bot</code>.</li>
      <li>Скопіюйте сюди токен із відповіді: <code>123456789:AA…</code></li>
    </ol>`}
    <div class="stat-row" style="align-items:center">
      <input type="text" style="flex:1;min-width:0" placeholder=${again ? "Токен іншого бота" : "Токен"} aria-label="Токен бота" autocomplete="off" spellcheck="false"
        value=${token} onInput=${e => setToken(e.currentTarget.value)} />
      ${again ? html`<${ArmedButton} question="Замінити бота? Ще раз" busyText="Перевіряю…" disabled=${!token.trim()} onConfirm=${save}>Замінити<//>`
        : html`<${ActionButton} busyText="Перевіряю…" disabled=${!token.trim()} onClick=${save}>Під'єднати<//>`}
    </div>`;
}

function TelegramSetup({ step }) {
  const [link, setLink] = useState(null);
  const [error, setError] = useState("");
  const hasToken = step.details?.token, hasAdmin = step.details?.admin;
  const claim = () => request("/api/setup/telegram/claim", "POST").then(r => { setLink(r); setError(""); }, e => setError(e.message));
  useEffect(() => {            // код живе 15 хвилин: поновлюємо самі, щоб кнопка завжди діяла
    if (!hasToken || hasAdmin) return;
    claim(); const id = setInterval(claim, 14 * 60000);
    return () => clearInterval(id);
  }, [hasToken, hasAdmin]);
  useEffect(() => {            // чекаємо, поки людина натисне Start у боті
    if (!link || hasAdmin) return;
    const id = setInterval(() => refresh("/api/setup").catch(() => {}), 3000);
    return () => clearInterval(id);
  }, [link, hasAdmin]);
  if (!hasToken) return html`<${TokenForm} />`;
  if (hasAdmin) return html`<p class="small">Кому доступний бот — <a href="?view=users"><b>Люди → Користувачі</b></a>. Під'єднати іншого бота:</p>
    <${TokenForm} again />`;
  return html`<p>Відкрийте бота й натисніть <b>Start</b> — станете адміністратором.</p>
    ${error ? html`<p class="bad-text small">${error}</p><div><button type="button" class="ghost" onClick=${claim}>Спробувати ще раз</button></div>`
      : link ? html`<div><a class="button" href=${link.link} target="_blank" rel="noopener">Відкрити @${link.username}</a></div>`
      : html`<p class="muted">Готую…</p>`}
    <p class="muted small">Кнопка лише для вас: хто натисне Start першим, той і адміністратор.</p>`;
}

// Живий рівень входу (той самий, що на «Схемі»): RMS за секунду, пік і остання фраза в dBFS.
// Рівень виставляють гучністю рації; підсилення карти — повзунок в AudioSettings (AB17X його ігнорує).
const TARGET_DB = -26;
const dbfs = v => (v > 0 ? 20 * Math.log10(v) : -Infinity);
const fmt = db => (Number.isFinite(db) ? `${db.toFixed(0)} dBFS` : "тиша");
function verdict(phrase, peak) {
  if (peak >= 0.98) return ["bad", "Надто гучно: зменште гучність рації"];
  if (!Number.isFinite(phrase)) return ["", "Скажіть щось у рацію"];
  if (phrase < -35) return ["warn", "Тихо: додайте гучність рації"];
  if (phrase > -18) return ["warn", "Гучно: трохи зменште гучність рації"];
  return ["ok", "Добре"];
}
function LiveLevel() {
  const [level, setLevel] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    const tick = () => request("/api/flow").then(r => { if (alive) { setLevel(r?.data?.level || null); setFailed(!r?.data); } },
      () => alive && setFailed(true));
    tick(); const id = setInterval(tick, 1000);
    return () => { alive = false; clearInterval(id); };
  }, []);
  if (failed && !level) return html`<p class="muted small">Рівня немає: ефір не працює.</p>`;
  const now = dbfs(level?.rms), peak = level?.peak || 0;
  const phrase = level?.phrase_age_s != null && level.phrase_age_s < 120 ? dbfs(level.phrase_rms) : -Infinity;
  const [tone, text] = verdict(phrase, peak);
  const share = db => (Number.isFinite(db) ? Math.max(0, Math.min(1, (db + 60) / 60)) : 0);
  return html`<div style="display:grid;gap:6px;margin-top:8px">
    <${Meter} label="Зараз" text=${fmt(now)} share=${share(now)} tone=${peak >= 0.98 ? "bad" : ""} title=${`Пік ${fmt(dbfs(peak))}`} />
    <p class=${`${tone ? `${tone}-text` : ""}`} title=${`Ціль для фрази ≈ ${TARGET_DB} dBFS`}><b>${text}</b>${Number.isFinite(phrase) ? ` · остання фраза ${fmt(phrase)}` : ""}</p>
  </div>`;
}

function SoundSetup({ wizard, step }) {
  return html`<${AudioSettings} key=${wizard ? step.state : ""} name="pi" alive=${true} canControl=${true} simple=${Boolean(wizard)} />
    <${LiveLevel} />`;
}

// Крок «Позивні»: з нуля — перший позивний просто тут, або перенести стару events.db.
// Сервер дозволяє перенесення лише без адміністратора й спершу робить копію поточної бази.
async function upload(file) {
  const response = await fetch("/api/setup/database/import", { method: "POST", body: file, credentials: "same-origin",
    headers: { "Content-Type": "application/octet-stream" } });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`);
  return body;
}
// Готова база: копії й Google Drive; перенесення іншої — лише на свіжій Pi.
function DatabaseDone() {
  return html`<p class="small">Копія бази — щодня. Завантажити чи відновити: <a href="?view=backups"><b>Дані → Резервні копії</b></a>.</p>
    <p class="small" style="margin-top:8px"><b>Копії на Google Drive</b></p>
    <${DriveConnect} />`;
}

// Рядок словника «назва: номери»; решта правил — на сторінці «Словники».
export const callsignLine = (name, numbers) => {
  const clean = name.replace(/[:#]/g, " ").trim().replace(/\s+/g, " "), list = numbers.split(/[\s,;]+/).filter(Boolean).join(" ");
  return clean && (list ? `${clean}: ${list}` : clean);
};
function CallsignForm() {
  const res = useResource("/api/dictionaries", 60000);
  const [name, setName] = useState(""), [numbers, setNumbers] = useState("");
  const entries = (res.data.value?.callsigns.entries || []).filter(e => e.enabled && e.raw_line.trim());
  const add = async () => {
    const { entries: all, version } = (await request("/api/dictionaries")).callsigns;
    const next = withCallsign(all, callsignLine(name, numbers));
    if (next !== all) {
      const saved = await request("/api/dictionaries/callsigns", "PUT", { entries: next, expected_version: version });
      put("/api/dictionaries", { ...resource("/api/dictionaries").data.peek(), callsigns: saved });   // видно одразу
    }
    setName(""); setNumbers("");
    refresh("/api/dictionaries"); refresh("/api/setup");
  };
  return html`<p>Кого чути в ефірі? Додайте хоча б один позивний, решту — будь-коли у «Словниках».</p>
    <div class="stat-row" style="align-items:center">
      <input type="text" style="flex:2;min-width:0" placeholder="Позивний: вишня" aria-label="Позивний" autocomplete="off" value=${name} onInput=${e => setName(e.currentTarget.value)} />
      <input type="text" style="flex:1;min-width:0" placeholder="Номери: 31 56" aria-label="Номери" autocomplete="off" value=${numbers} onInput=${e => setNumbers(e.currentTarget.value)} />
      <${ActionButton} busyText="Додаю…" disabled=${!callsignLine(name, "")} onClick=${add}>Додати<//>
    </div>
    <p class="muted small">Без номерів — якщо позивний звучить сам.</p>
    ${entries.length > 0 && html`<p class="small ok-text">Є: ${entries.slice(-5).map(e => e.raw_line).join(" · ")}${entries.length > 5 ? ` і ще ${entries.length - 5}` : ""}</p>`}`;
}

// Лише коли клієнт Google уже є (файл з образу чи база): налаштування в Google Cloud — не для майстра.
function DriveImport({ onImported }) {
  const s = useResource("/api/gdrive", 5000).data.value;
  if (!s?.client) return null;
  return html`<${DriveConnect} upload=${false} /><${DriveBackups} onImported=${onImported} />`;
}

function DatabaseSetup({ step }) {
  const [file, setFile] = useState(null);
  const [done, setDone] = useState(null);
  const picker = useRef(null);
  if (done) return html`<p class="ok-text">Базу перенесено: позивних і команд ${done.counts.entries}, подій ${done.counts.events}.</p>`;
  return html`<${CallsignForm} />
    ${step.state !== "done" && html`<details class="wizard-more"><summary>Перенести стару базу</summary><div>
      <p class="muted small">Файл копії — на старому пристрої: «Дані → Резервні копії».</p>
      <div class="stat-row" style="align-items:center">
        <input ref=${picker} type="file" accept=".db,.sqlite,.sqlite3" hidden onChange=${e => setFile(e.currentTarget.files[0] || null)} />
        <button type="button" class="ghost small-button" onClick=${() => picker.current?.click()}>${file ? "Інший файл…" : "Вибрати файл…"}</button>
        ${file && html`<${ArmedButton} class="ghost small-button" question="Замінити базу? Ще раз" busyText="Переношу…"
          onConfirm=${async () => { const r = await upload(file); setDone(r); refresh("/api/setup"); }}>Перенести ${file.name}<//>`}
      </div>
      <${DriveImport} onImported=${r => { setDone(r); refresh("/api/setup"); }} /></div>
    </details>`}`;
}

// Mini App: публічна адреса API через Tailscale Funnel цього пристрою; бот сам дає телефонам посилання на неї.
function MiniappSetup({ step }) {
  const on = async value => { await request("/api/setup/miniapp", "POST", { on: value }); refresh("/api/setup"); };
  const approve = step.details?.approve;
  if (step.state === "done") return html`<p class="small">Ефір і архів відкриваються в Telegram.</p>
    <${ArmedButton} class="ghost small-button" question="Телефони втратять доступ?" onConfirm=${() => on(false)}>Вимкнути Mini App<//>`;
  if (approve) return html`<p>Дозвольте публічну адресу в Tailscale — один раз.</p>
    <a class="button" href=${approve} target="_blank" rel="noopener">Дозволити</a>`;
  if (step.summary.startsWith("Вимкнено")) return html`<p>Ефір і архів у телефоні, просто в Telegram. Бачать лише користувачі бота.</p>
    <${ActionButton} busyText="Вмикаю…" onClick=${() => on(true)}>Увімкнути<//>`;
  return html`<p class="muted">${step.summary}</p>`;
}

// Ключ пристрою в Tailscale типово згасає за пів року: показуємо, лише поки це не вимкнено.
function KeyExpiry({ step }) {
  const at = Date.parse(step?.details?.key_expiry || "");
  if (!at) return null;
  return html`<p class="small warn-text">${new Date(at).toLocaleDateString("uk-UA")} Pi зникне з мережі. Щоб цього не сталося: ${" "}
    <a href="https://login.tailscale.com/admin/machines" target="_blank" rel="noopener"><b>консоль Tailscale</b></a> → ця Pi → «⋯» → Disable key expiry.</p>`;
}
function TailscaleInfo({ step }) {
  return html`<p class="small">Пристрої мережі — у <a href="https://login.tailscale.com/admin/machines" target="_blank" rel="noopener"><b>консолі Tailscale</b></a>.</p>
    <${KeyExpiry} step=${step} />`;
}

// Що розгортається в рядку кожного кроку (панель). У режимі налаштування — лише вхід Tailscale.
const BODY = {
  wifi: () => html`<${WifiSettings} />`,
  tailscale: TailscaleInfo,
  update: () => html`<${CodeUpdates} />`,
  database: ({ step }) => (step.state === "done" ? html`<${DatabaseDone} />` : html`<${DatabaseSetup} step=${step} />`),
  model: ({ step }) => html`<${ModelLibrary} hint=${step.state !== "done" || step.details?.version === "stock"} />`,
  telegram: ({ step }) => html`<${TelegramSetup} step=${step} />`,
  miniapp: ({ step }) => html`<${MiniappSetup} step=${step} />`,
  sound: SoundSetup,
};

function Step({ step, open: initial }) {
  const [tone, label] = step.optional && step.state === "todo" ? ["", "не ввімкнено"] : STATE[step.state] || STATE.unknown;
  const body = step.state === "skip" ? null : BODY[step.id];
  const [open, setOpen] = useState(initial);
  // Крок щойно став готовим: згортаємо й підсвічуємо, щоб результат було видно. «Звук» лишається — там ще рівень.
  const [fresh, setFresh] = useState(false);
  const before = useRef(step.state);
  useEffect(() => {
    const finished = before.current === "todo" && step.state === "done";
    before.current = step.state;
    setFresh(finished);
    if (!finished) return;
    if (step.id !== "sound") setOpen(false);
    const id = setTimeout(() => setFresh(false), 15000);
    return () => clearTimeout(id);
  }, [step.state]);
  const toggle = Boolean(body);
  return html`<div class=${`setup-step${toggle ? " expandable" : ""}${open ? " open" : ""}`} id=${`setup-${step.id}`}>
    <div role=${toggle ? "button" : undefined} tabindex=${toggle ? 0 : undefined} aria-expanded=${toggle ? open : undefined}
      onClick=${toggle ? () => setOpen(!open) : undefined}
      onKeyDown=${toggle ? e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(!open); } } : undefined}>
      <${Row} tone=${fresh ? "new" : tone} icon=${html`<${Icon} name=${ICONS[step.id] || "check"} size=${18} />`}
        title=${step.title} text=${step.summary}>
        <${Chip} tone=${tone}>${fresh ? "✓ щойно готово" : label}<//>
      <//>
    </div>
    ${body && open && html`<div class="setup-action"><${body} step=${step} /></div>`}
  </div>`;
}

// ---------- Майстер: один крок на екрані ----------
const WIZARD = [["tailscale", "Tailscale"], ["database", "Позивні"], ["telegram", "Telegram-бот"], ["sound", "Звук"],
  ["model", "Модель"], ["miniapp", "Радіо в телефоні"], ["finish", "Перевірка"]];
const WIZARD_BODY = { ...BODY,
  database: DatabaseSetup,
  sound: ({ step }) => html`<p>З'єднайте звукову карту з рацією і вставте її в USB.</p><${SoundSetup} wizard step=${step} />`,
  model: ({ step }) => html`${step.state === "done" && html`<p>Модель уже працює. Маєте свою — додайте, ні — просто «Далі».</p>`}<${ModelLibrary} />`,
};
const KEEP = "radio345:wizard";     // крок переживає перезавантаження й перехід на іншу сторінку цієї вкладки
const kept = () => { try { return sessionStorage.getItem(KEEP); } catch (_) { return null; } };
const keep = id => { try { id ? sessionStorage.setItem(KEEP, id) : sessionStorage.removeItem(KEEP); } catch (_) { /* приватне вікно */ } };
const settled = step => !step || step.state === "done" || step.state === "skip";
export const firstStep = steps => WIZARD.map(([id]) => id).find(id => { const s = steps.find(x => x.id === id); return s && !settled(s) && !s.optional; }) || "finish";

function WizardFrame({ id, children }) {
  const at = WIZARD.findIndex(w => w[0] === id);
  return html`<div class="data-page"><${Panel} id="setup-status" class="wizard">
    <div class="wizard-head"><span class="eyebrow">Крок ${at + 1} / ${WIZARD.length}</span>
      <span class="wizard-dots" aria-hidden="true">${WIZARD.map(([key], i) => html`<i key=${key} class=${i < at ? "past" : i === at ? "now" : ""}></i>`)}</span></div>
    ${children}
  <//></div>`;
}

// Останній крок: чекаємо нову фразу з текстом — це й доводить, що працює весь шлях.
function Finish({ steps, go }) {
  const items = useResource("/api/live?limit=5", 2000).data.value?.items;
  const seen = useRef(null);
  const [heard, setHeard] = useState(null);
  useEffect(() => {
    if (!items) return;
    if (!seen.current) seen.current = new Set(items.map(i => i.id));
    const fresh = items.find(i => i.text && !seen.current.has(i.id));
    if (fresh) setHeard(fresh.text);
  }, [items]);
  const left = WIZARD.filter(([id]) => { const s = steps.find(x => x.id === id); return s && !settled(s) && !s.optional; });
  return html`${left.length > 0 && html`<p class="warn-text">Ще не зроблено: ${left.map(([id, title], i) => html`${i ? ", " : ""}<button type="button" class="link-button" style="margin:0" onClick=${() => go(id)}>${title}</button>`)}</p>`}
    ${heard ? html`<p class="ok-text"><b>Усе працює!</b> Почуто:</p><p class="wizard-heard">«${heard}»</p>`
      : html`<p><b>Скажіть щось у рацію.</b> За кілька секунд тут з'явиться текст.</p><${LiveLevel} />`}
    <${KeyExpiry} step=${steps.find(x => x.id === "tailscale")} />`;
}

function Wizard({ steps, onDone }) {
  const [id, setId] = useState(() => { const old = kept(); return WIZARD.some(w => w[0] === old) ? old : firstStep(steps); });
  useEffect(() => { keep(id); }, [id]);
  const at = WIZARD.findIndex(w => w[0] === id), step = steps.find(x => x.id === id);
  const done = settled(step), Body = step?.state === "skip" ? null : WIZARD_BODY[id];
  const last = id === "finish";
  return html`<${WizardFrame} id=${id}>
    <h2>${WIZARD[at][1]}${!last && done ? html` <${Chip} tone="ok">✓ готово<//>` : ""}</h2>
    <div class="wizard-body" key=${id}>
      ${last ? html`<${Finish} steps=${steps} go=${setId} />` : Body ? html`<${Body} step=${step} />` : html`<p class="muted">${step?.summary || ""}</p>`}
    </div>
    <div class="wizard-foot">
      ${at > 0 ? html`<button type="button" class="ghost" onClick=${() => setId(WIZARD[at - 1][0])}>Назад</button>` : html`<span></span>`}
      ${last ? html`<button type="button" onClick=${onDone}>Завершити</button>`
        : html`<button type="button" class=${done ? "" : "ghost"} onClick=${() => setId(WIZARD[at + 1][0])}>${done ? "Далі" : step?.optional ? "Пропустити" : "Пізніше"}</button>`}
    </div>
  <//>`;
}

export default function Setup({ mode = "panel" }) {
  const res = useResource(mode === "setup" ? null : "/api/setup", 5000);
  const s = res.data.value;
  const wanted = route.value.params?.step;
  if (mode === "setup") return html`<${WizardFrame} id="tailscale"><h2>Tailscale</h2><div class="wizard-body"><${TailscaleLogin} /></div><//><${Toast} />`;
  if (!s) return html`<div class="data-page"><${Panel} title="Система">
    <p class="muted">${res.error.value ? `Стан недоступний. ${res.error.value.message}` : "Завантаження…"}</p><//></div>`;
  if (mode === "wizard") return html`<${Wizard} steps=${s.steps} onDone=${() => { keep(null); location.assign("/"); }} /><${Toast} />`;
  return html`<div class="data-page">
    <${Panel} id="setup-status" class="storage-hero" title=${html`<${Icon} name="system" size=${18} />Система`}
      actions=${!s.ready && s.platform?.startsWith("linux") && html`<a class="button ghost small-button" href="/?view=wizard">Майстер</a>`}>
      <p class="muted small">${s.host}. Натисніть рядок, щоб змінити.</p>
      <div class="rows">${s.steps.map(step => html`<${Step} key=${step.id} step=${step}
        open=${(step.state === "todo" && !step.optional) || step.id === wanted} />`)}</div>
    <//>
  </div>`;
}
