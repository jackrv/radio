// «Налаштування → Система»: рядки пристрою (/api/setup) — мережа, Tailscale, код, база, модель, Telegram,
// Mini App, звук. Рядок розгортається й дає змінити своє; на свіжій Pi це майстер першого ввімкнення:
// кроки «потрібно» розгорнуті одразу. mode="setup" — режим налаштування свіжої Pi (server/setup_mode.py,
// домашня мережа до Tailscale): там доступна лише дія «Підключити Tailscale».
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { ActionButton, ArmedButton, Chip, Meter, Panel, Row } from "../ui.js";
import { Icon } from "../icons.js";
import { route } from "../router.js";
import { AudioSettings, CodeUpdates } from "./system.js";
import { WifiSettings } from "../wifi.js";
import { ModelLibrary } from "../models.js";
import { DriveBackups, DriveConnect } from "../drive.js";

const ICONS = { wifi: "network", tailscale: "tunnel", update: "code", database: "data", model: "wave", telegram: "telegram", miniapp: "tunnel", sound: "wave" };
const STATE = {
  done: ["ok", "готово"], todo: ["warn", "потрібно"], skip: ["", "не для цього пристрою"], unknown: ["bad", "невідомо"],
};

// Вхід Tailscale з режиму налаштування: посилання на вхід, потім — посилання на панель із ключем.
function TailscaleLogin() {
  const [t, setT] = useState(null);
  const poll = () => request("/api/setup/tailscale").then(setT, () => {});
  useEffect(() => { poll(); const id = setInterval(poll, 3000); return () => clearInterval(id); }, []);
  if (t?.panel_url) return html`<p class="ok-text small">Tailscale підключено. Далі — у панелі:${" "}
    <a href=${t.panel_url}><b>відкрити панель</b></a>. Збережіть посилання: у ньому ключ доступу.</p>`;
  if (t?.state === "Running") return html`<p class="small"><b>Tailscale підключено, панель уже запускається.</b></p>
    <ol class="small" style="margin:4px 0 0;padding-left:18px">
      <li>На комп'ютері чи телефоні з вашим Tailscale відкрийте${" "}<a href=${`http://${t.name}:8766/`}><b>${t.name}:8766</b></a>:
        дві хвилини після підключення там є посилання на панель із ключем.</li>
      <li>Не встигли — у терміналі (ім'я користувача те, що задали в Imager):<br />
        <code>ssh ${"<користувач>"}@${location.hostname} radio345-hub/r345 link</code><br />
        і відкрийте надруковане посилання повністю. Коли під'єднаєте бота, вистачить написати йому <code>/panel</code>.</li>
    </ol>`;
  return html`${t?.auth_url ? html`<p class="small">Увійдіть в обліковий запис Tailscale:${" "}
        <a href=${t.auth_url} target="_blank" rel="noopener"><b>${t.auth_url}</b></a></p>
        <p class="muted small">Після входу сторінка сама покаже посилання на панель. У консолі Tailscale для цього пристрою вимкніть «Key expiry».</p>`
      : t?.started ? html`<p class="muted small">Чекаємо посилання для входу…</p>`
      : html`<p class="muted small">Pi під'єднається до вашої мережі Tailscale; панель далі буде доступна лише через неї.</p>`}
    ${!t?.auth_url && html`<${ActionButton} busyText="Запускаємо…" onClick=${() => request("/api/setup/tailscale", "POST").then(setT)}>Підключити Tailscale<//>`}`;
}

// Крок Telegram у панелі: токен від BotFather → перевірка й збереження в базу → посилання з кодом
// для першого адміністратора (адміністратором стає лише той, хто прийде за ним).
function TokenForm({ again }) {
  const [token, setToken] = useState("");
  const [bot, setBot] = useState(null);
  return html`${!again && html`<ol class="small muted" style="margin:4px 0 8px;padding-left:18px">
      <li>Відкрийте в Telegram <a href="https://t.me/BotFather" target="_blank" rel="noopener"><b>@BotFather</b></a> і надішліть <code>/newbot</code>.</li>
      <li>Дайте ботові назву, потім ім'я користувача, що закінчується на <code>bot</code>.</li>
      <li>BotFather надішле токен вигляду <code>123456789:AA…</code> — скопіюйте його сюди.</li>
    </ol>`}
    <div class="stat-row" style="align-items:center">
      <input type="text" style="flex:1;min-width:0" placeholder=${again ? "Новий токен від BotFather" : "Токен від BotFather"} autocomplete="off" spellcheck="false"
        value=${token} onInput=${e => { setToken(e.currentTarget.value); setBot(null); }} />
      <${ActionButton} class="ghost" busyText="Перевіряю…" disabled=${!token.trim()}
        onClick=${() => request("/api/setup/telegram/check", "POST", { token }).then(setBot)}>Перевірити<//>
    </div>
    ${bot && html`<p class="small ok-text">Бот знайдено: <b>@${bot.username}</b>${bot.name ? ` · ${bot.name}` : ""}</p>
      <${ActionButton} busyText="Зберігаю…" onClick=${() => request("/api/setup/telegram/token", "POST", { token })
        .then(r => { setToken(""); setBot(null); refresh("/api/setup"); if (!r.restarted) throw new Error("Токен збережено, але бот не перезапустився: на Pi — sudo systemctl restart radio345-bot (служби немає — sudo sh deploy/hub/install.sh --units)"); })}>${again ? "Замінити токен і перезапустити бота" : "Зберегти й запустити бота"}<//>`}`;
}

function TelegramSetup({ step }) {
  const [link, setLink] = useState(null);
  const hasToken = step.details?.token, hasAdmin = step.details?.admin;
  useEffect(() => {            // чекаємо, поки людина натисне Start у боті
    if (!link || hasAdmin) return;
    const id = setInterval(() => refresh("/api/setup"), 3000);
    return () => clearInterval(id);
  }, [link, hasAdmin]);
  if (!hasToken) return html`<${TokenForm} />`;
  // Готовий бот: адміністратори — у «Користувачах», тут лише заміна бота.
  if (hasAdmin) return html`<p class="small">Адміністратори й користувачі бота — у${" "}<a href="?view=users"><b>Люди → Користувачі</b></a>.
      Інший бот — новий токен від @BotFather:</p>
    <${TokenForm} again />`;
  // Головна дія — сама кнопка-посилання в Telegram; нове посилання — дрібна вторинна дія.
  return link ? html`<p class="small">Натисніть кнопку: відкриється бот @${link.username}, у ньому — <b>Start</b>, і ви адміністратор.
        Писати <code>/start</code> вручну не треба: у посиланні одноразовий код.</p>
      <div class="stat-row" style="align-items:center">
        <a class="button" href=${link.link} target="_blank" rel="noopener">Відкрити @${link.username} у Telegram</a>
        <button type="button" class="link-button" style="margin:0"
          onClick=${() => request("/api/setup/telegram/claim", "POST").then(setLink)}>нове посилання</button>
      </div>
      <p class="muted small">Діє 15 хвилин, лише один раз. Не пересилайте: хто прийде першим, той і адміністратор.</p>`
    : html`<p class="muted small">Бот працює. Залишилося стати його адміністратором.</p>
      <${ActionButton} busyText="Готую посилання…" onClick=${() => request("/api/setup/telegram/claim", "POST").then(setLink)}>Стати адміністратором бота<//>`;
}

// Живий рівень входу (той самий, що на «Схемі»): RMS за секунду, пік і остання фраза в dBFS.
// Рівень виставляють гучністю рації; підсилення карти — повзунок в AudioSettings (AB17X його ігнорує).
const TARGET_DB = -26;
const dbfs = v => (v > 0 ? 20 * Math.log10(v) : -Infinity);
const fmt = db => (Number.isFinite(db) ? `${db.toFixed(0)} dBFS` : "тиша");
function verdict(phrase, peak) {
  if (peak >= 0.98) return ["bad", "Перевантаження: піки впираються в 0 dBFS — зменште гучність на рації"];
  if (!Number.isFinite(phrase)) return ["", "Скажіть щось у рацію: рівень фрази з'явиться тут"];
  if (phrase < -35) return ["warn", "Тихо: додайте гучність на рації"];
  if (phrase > -18) return ["warn", "Гучно: трохи зменште гучність на рації"];
  return ["ok", "Рівень добрий"];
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
  if (failed && !level) return html`<p class="muted small">Живий рівень недоступний: ефір не працює або панель не на Pi.</p>`;
  const now = dbfs(level?.rms), peak = level?.peak || 0;
  const phrase = level?.phrase_age_s != null && level.phrase_age_s < 120 ? dbfs(level.phrase_rms) : -Infinity;
  const [tone, text] = verdict(phrase, peak);
  const share = db => (Number.isFinite(db) ? Math.max(0, Math.min(1, (db + 60) / 60)) : 0);
  return html`<div style="display:grid;gap:6px;margin-top:8px">
    <${Meter} label="Зараз" text=${fmt(now)} share=${share(now)} tone=${peak >= 0.98 ? "bad" : ""}
      title=${`Пік ${fmt(dbfs(peak))}; ціль для фрази ≈ ${TARGET_DB} dBFS`} />
    <p class=${`small ${tone ? `${tone}-text` : "muted"}`}>Остання фраза: <b>${fmt(phrase)}</b> · ціль ≈ ${TARGET_DB} dBFS. ${text}.</p>
  </div>`;
}

function SoundSetup() {
  return html`<${AudioSettings} name="pi" alive=${true} canControl=${true} />
    <${LiveLevel} />`;
}

// Крок «База»: з нуля — у «Словники» (хоча б один позивний), або перенести стару events.db.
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
  return html`<p class="small">Копії бази щодня й перед змінами; завантажити чи відновити —${" "}
      <a href="?view=backups"><b>Дані → Резервні копії</b></a>. Щоб перенести базу на іншу Pi, там же — «завантажити» біля копії.</p>
    <p class="small" style="margin-top:8px"><b>Google Drive:</b> після кожної копії вона вивантажується на Диск.</p>
    <${DriveConnect} />`;
}

function DatabaseSetup() {
  const [file, setFile] = useState(null);
  const [done, setDone] = useState(null);
  const picker = useRef(null);
  if (done) return html`<p class="ok-text small">Базу перенесено: словник ${done.counts.entries},
    подій ${done.counts.events}, користувачів ${done.counts.users}.${done.backup ? " Попередню збережено в копії." : ""}</p>`;
  return html`<p class="small"><b>З нуля:</b> додайте хоча б один позивний у${" "}<a href="?view=dictionaries"><b>Словники</b></a> — без нього приймач не стартує.</p>
    <p class="small" style="margin-top:8px"><b>Перенести стару:</b> на старій Pi чи Mac — «Дані → Резервні копії»: «завантажити» біля копії
      або «Вивантажити зараз» на Google Drive. Архів записів не переноситься. Приймач на час копіювання зупиниться.</p>
    <div class="stat-row" style="align-items:center">
      <input ref=${picker} type="file" accept=".db,.sqlite,.sqlite3" hidden onChange=${e => setFile(e.currentTarget.files[0] || null)} />
      <button type="button" class="ghost small-button" onClick=${() => picker.current?.click()}>${file ? "Інший файл…" : "Вибрати файл бази…"}</button>
      ${file && html`<${ArmedButton} class="ghost" question="Замінити базу? Ще раз" busyText="Переношу…"
        onConfirm=${async () => { const r = await upload(file); setDone(r); refresh("/api/setup"); }}>Перенести ${file.name}<//>`}
    </div>
    <p class="small" style="margin-top:8px"><b>З Google Drive:</b></p>
    <${DriveConnect} upload=${false} />
    <${DriveBackups} onImported=${r => { setDone(r); refresh("/api/setup"); }} />`;
}

// Mini App: публічна адреса API через Tailscale Funnel цього пристрою; бот сам дає телефонам посилання на неї.
function MiniappSetup({ step }) {
  const on = async value => { await request("/api/setup/miniapp", "POST", { on: value }); refresh("/api/setup"); };
  const approve = step.details?.approve;
  if (step.state === "done") return html`<p class="small">Бот дає телефонам посилання на публічну адресу API цього пристрою
      (Tailscale Funnel). Вимкнути — і Mini App у телефонах перестане відкриватися.</p>
    <${ArmedButton} class="ghost small-button" question="Телефони втратять доступ?" onConfirm=${() => on(false)}>Вимкнути Mini App<//>`;
  if (approve) return html`<p class="small">Tailscale ще не дозволяє публічні адреси у вашій мережі. Відкрийте посилання, увімкніть Funnel —
      і крок завершиться сам.</p>
    <a class="button" href=${approve} target="_blank" rel="noopener">Дозволити Funnel у Tailscale</a>`;
  if (step.summary.startsWith("Вимкнено")) return html`<p class="small">API для Mini App отримає публічну HTTPS-адресу цього пристрою
      (Tailscale Funnel). Панель і ефір не публікуються; дані бачать лише користувачі бота.</p>
    <${ActionButton} busyText="Вмикаю…" onClick=${() => on(true)}>Увімкнути Mini App<//>`;
  return html`<p class="small muted">${step.summary}</p>`;
}

function TailscaleInfo() {
  return html`<p class="small">Пристрої мережі й вхід — у${" "}<a href="https://login.tailscale.com/admin/machines" target="_blank" rel="noopener"><b>консолі Tailscale</b></a>.
    Для цього пристрою там має бути вимкнено «Key expiry», інакше за пів року панель і бот зникнуть з мережі.</p>`;
}

// Що розгортається в рядку кожного кроку (панель). У режимі налаштування — лише вхід Tailscale.
const BODY = {
  wifi: () => html`<${WifiSettings} />`,
  tailscale: TailscaleInfo,
  update: () => html`<${CodeUpdates} />`,
  database: ({ step }) => (step.state === "done" ? html`<${DatabaseDone} />` : html`<${DatabaseSetup} />`),
  model: ({ step }) => html`<${ModelLibrary} hint=${step.state !== "done" || step.details?.version === "stock"} />`,
  telegram: ({ step }) => html`<${TelegramSetup} step=${step} />`,
  miniapp: ({ step }) => html`<${MiniappSetup} step=${step} />`,
  sound: () => html`<${SoundSetup} />`,
};

function Step({ step, index, mode, open: initial }) {
  const [tone, label] = STATE[step.state] || STATE.unknown;
  const body = mode === "setup" ? (step.id === "tailscale" ? TailscaleLogin : null)
    : step.state === "skip" ? null : BODY[step.id];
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
  const toggle = body && mode !== "setup";
  return html`<div class=${`setup-step${toggle ? " expandable" : ""}${open ? " open" : ""}`} id=${`setup-${step.id}`}>
    <div role=${toggle ? "button" : undefined} tabindex=${toggle ? 0 : undefined} aria-expanded=${toggle ? open : undefined}
      onClick=${toggle ? () => setOpen(!open) : undefined}
      onKeyDown=${toggle ? e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(!open); } } : undefined}>
      <${Row} tone=${fresh ? "new" : tone} icon=${html`<${Icon} name=${ICONS[step.id] || "check"} size=${18} />`}
        title=${`${index + 1}. ${step.title}`} text=${step.summary}>
        <${Chip} tone=${tone}>${fresh ? "✓ щойно готово" : label}<//>
      <//>
    </div>
    ${body && (open || mode === "setup") && html`<div class="setup-action"><${body} step=${step} /></div>`}
  </div>`;
}

export default function Setup({ mode = "panel" }) {
  const res = useResource("/api/setup", 15000);
  const s = res.data.value;
  const wanted = route.value.params?.step;
  if (!s) return html`<div class="data-page"><${Panel} title="Система">
    <p class="muted">${res.error.value ? `Стан недоступний. ${res.error.value.message}` : "Завантаження…"}</p><//></div>`;
  const counted = s.steps.filter(x => x.state !== "skip");
  const done = counted.filter(x => x.state === "done").length;
  const wizard = mode === "setup" || !s.ready;
  return html`<div class="data-page">
    <${Panel} id="setup-status" class="storage-hero" title=${html`<${Icon} name=${wizard ? "check" : "system"} size=${18} />${wizard ? "Майстер першого ввімкнення" : "Система"}`}>
      ${wizard && html`<${Meter} label=${s.host} text=${`${done} з ${counted.length}`} share=${counted.length ? done / counted.length : 0} tone="warn" />`}
      <p class="muted small">${mode === "setup" ? "Режим налаштування: сторінка відкрита в домашній мережі, доки не підключено Tailscale. Решта кроків — у панелі."
        : wizard ? "Кроки «потрібно» розгорнуті: зробіть їх по черзі. Готові рядки розгортаються натисканням."
        : `${s.host}: усе налаштовано. Натисніть рядок, щоб змінити.`}</p>
      <div class="rows">${s.steps.map((step, i) => html`<${Step} key=${step.id} step=${step} index=${i} mode=${mode}
        open=${step.state === "todo" || step.id === wanted} />`)}</div>
    <//>
  </div>`;
}
