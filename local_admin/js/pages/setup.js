// «Налаштування → Майстер»: стан кроків першого ввімкнення Pi (/api/setup). На робочій Pi усі кроки
// «готово», нічого не змінюється. mode="setup" — та сама сторінка в режимі налаштування свіжої Pi
// (server/setup_mode.py, домашня мережа до Tailscale): там доступна лише дія «Підключити Tailscale».
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { ActionButton, ArmedButton, Chip, Meter, Panel, Row } from "../ui.js";
import { Icon } from "../icons.js";
import { AudioSettings } from "./system.js";
import { ModelLibrary } from "../models.js";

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
  if (t?.state === "Running") return html`<div class="setup-action" style="padding:2px 12px 6px"><p class="small">Tailscale підключено.
    Посилання на панель з ключем показано там, де натиснули «Підключити». Інакше — з Mac у терміналі:
    <code>ssh ${"<користувач>"}@${location.hostname} 'cd ~/radio345-hub && ./r345 link'</code> і в посиланні замініть
    <code>127.0.0.1</code> на <code>${t.name || "адресу Pi в Tailscale"}</code>.</p></div>`;
  return html`<div class="setup-action" style="padding:2px 12px 6px">
    ${t?.auth_url ? html`<p class="small">Увійдіть в обліковий запис Tailscale:${" "}
        <a href=${t.auth_url} target="_blank" rel="noopener"><b>${t.auth_url}</b></a></p>
        <p class="muted small">Після входу сторінка сама покаже посилання на панель. У консолі Tailscale для цього пристрою вимкніть «Key expiry».</p>`
      : t?.started ? html`<p class="muted small">Чекаємо посилання для входу…</p>`
      : html`<p class="muted small">Pi під'єднається до вашої мережі Tailscale; панель далі буде доступна лише через неї.</p>`}
    ${!t?.auth_url && html`<${ActionButton} busyText="Запускаємо…" onClick=${() => request("/api/setup/tailscale", "POST").then(setT)}>Підключити Tailscale<//>`}
  </div>`;
}

// Крок Telegram у панелі: токен від BotFather → перевірка й збереження в базу → посилання з кодом
// для першого адміністратора (адміністратором стає лише той, хто прийде за ним).
function TelegramSetup({ step }) {
  const [token, setToken] = useState("");
  const [bot, setBot] = useState(null);
  const [link, setLink] = useState(null);
  const hasToken = step.details?.token, hasAdmin = step.details?.admin;
  useEffect(() => {            // чекаємо, поки людина натисне Start у боті
    if (!link || hasAdmin) return;
    const id = setInterval(() => refresh("/api/setup"), 3000);
    return () => clearInterval(id);
  }, [link, hasAdmin]);
  if (!hasToken) return html`<div class="setup-action" style="padding:2px 12px 6px">
    <ol class="small muted" style="margin:4px 0 8px;padding-left:18px">
      <li>Відкрийте в Telegram <a href="https://t.me/BotFather" target="_blank" rel="noopener"><b>@BotFather</b></a> і надішліть <code>/newbot</code>.</li>
      <li>Дайте ботові назву, потім ім'я користувача, що закінчується на <code>bot</code>.</li>
      <li>BotFather надішле токен вигляду <code>123456789:AA…</code> — скопіюйте його сюди.</li>
    </ol>
    <div class="stat-row" style="align-items:center">
      <input type="text" style="flex:1;min-width:0" placeholder="Токен від BotFather" autocomplete="off" spellcheck="false"
        value=${token} onInput=${e => { setToken(e.currentTarget.value); setBot(null); }} />
      <${ActionButton} class="ghost" busyText="Перевіряю…" disabled=${!token.trim()}
        onClick=${() => request("/api/setup/telegram/check", "POST", { token }).then(setBot)}>Перевірити<//>
    </div>
    ${bot && html`<p class="small ok-text">Бот знайдено: <b>@${bot.username}</b>${bot.name ? ` · ${bot.name}` : ""}</p>
      <${ActionButton} busyText="Зберігаю…" onClick=${() => request("/api/setup/telegram/token", "POST", { token })
        .then(r => { setToken(""); refresh("/api/setup"); if (!r.restarted) throw new Error("Токен збережено, але бот не перезапустився: на Pi — sudo systemctl restart radio345-bot (служби немає — sudo sh deploy/hub/install.sh --units)"); })}>Зберегти й запустити бота<//>`}
  </div>`;
  // Головна дія — сама кнопка-посилання в Telegram; нове посилання — дрібна вторинна дія.
  if (!hasAdmin) return html`<div class="setup-action" style="padding:2px 12px 6px">
    ${link ? html`<p class="small">Натисніть кнопку: відкриється бот @${link.username}, у ньому — <b>Start</b>, і ви адміністратор.
        Писати <code>/start</code> вручну не треба: у посиланні одноразовий код.</p>
      <div class="stat-row" style="align-items:center">
        <a class="button" href=${link.link} target="_blank" rel="noopener">Відкрити @${link.username} у Telegram</a>
        <button type="button" class="link-button" style="margin:0"
          onClick=${() => request("/api/setup/telegram/claim", "POST").then(setLink)}>нове посилання</button>
      </div>
      <p class="muted small">Діє 15 хвилин, лише один раз. Не пересилайте: хто прийде першим, той і адміністратор.</p>`
    : html`<p class="muted small">Бот працює. Залишилося стати його адміністратором.</p>
      <${ActionButton} busyText="Готую посилання…" onClick=${() => request("/api/setup/telegram/claim", "POST").then(setLink)}>Стати адміністратором бота<//>`}
  </div>`;
  return null;
}

// Живий рівень входу (той самий, що на «Схемі»): RMS за секунду, пік і остання фраза в dBFS.
// Підсилення карти з панелі не регулюється (AB17X його ігнорує) — рівень виставляють на рації.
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

function SoundSetup({ open }) {
  const [show, setShow] = useState(open);
  if (!show) return html`<div class="setup-action" style="padding:0 12px 6px">
    <button type="button" class="ghost small-button" onClick=${() => setShow(true)}>Перевірити рівень і карту</button></div>`;
  return html`<div class="setup-action" style="padding:2px 12px 6px">
    <${AudioSettings} name="pi" alive=${true} canControl=${true} />
    <${LiveLevel} />
  </div>`;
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
function DatabaseSetup() {
  const [file, setFile] = useState(null);
  const [done, setDone] = useState(null);
  const picker = useRef(null);
  if (done) return html`<p class="ok-text small" style="padding:2px 12px 6px">Базу перенесено: словник ${done.counts.entries},
    подій ${done.counts.events}, користувачів ${done.counts.users}.${done.backup ? " Попередню збережено в копії." : ""}</p>`;
  return html`<div class="setup-action" style="padding:2px 12px 6px">
    <p class="small"><b>З нуля:</b> додайте хоча б один позивний у${" "}<a href="?view=dictionaries"><b>Словники</b></a> — без нього приймач не стартує.</p>
    <p class="small" style="margin-top:8px"><b>Перенести стару:</b> файл <code>events.db</code> зі старої Pi чи Mac або копія з <code>.local-backups</code>.
      Архів записів не переноситься. Приймач на час копіювання зупиниться.</p>
    <div class="stat-row" style="align-items:center">
      <input ref=${picker} type="file" accept=".db,.sqlite,.sqlite3" hidden onChange=${e => setFile(e.currentTarget.files[0] || null)} />
      <button type="button" class="ghost small-button" onClick=${() => picker.current?.click()}>${file ? "Інший файл…" : "Вибрати файл бази…"}</button>
      ${file && html`<${ArmedButton} class="ghost" question="Замінити базу? Ще раз" busyText="Переношу…"
        onConfirm=${async () => { const r = await upload(file); setDone(r); refresh("/api/setup"); }}>Перенести ${file.name}<//>`}
    </div>
  </div>`;
}

// Крок «Модель»: тека whisper-tiny (з Mac — .local-data/models/whisper-tiny, приховану теку показує Cmd+Shift+.).
// Файли йдуть по одному; сервер перевіряє набір, зберігає попередню модель і перезапускає розпізнавання.
async function post(path, body) {
  const response = await fetch(path, { method: "POST", body, credentials: "same-origin",
    headers: body ? { "Content-Type": "application/octet-stream" } : {} });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${response.status}`);
  return data;
}
// Mini App: публічна адреса API через Tailscale Funnel цього пристрою; бот сам дає телефонам посилання на неї.
function MiniappSetup({ step }) {
  const on = async value => { await request("/api/setup/miniapp", "POST", { on: value }); refresh("/api/setup"); };
  const approve = step.details?.approve;
  if (step.state === "done") return html`<p class="small muted" style="padding:2px 12px 6px">Бот веде телефони на цю адресу сам.
    <${ArmedButton} class="link-button" question="Телефони втратять доступ. Вимкнути?" onConfirm=${() => on(false)}>вимкнути<//></p>`;
  return html`<div class="setup-action" style="padding:2px 12px 6px">
    ${approve ? html`<p class="small">Tailscale ще не дозволяє публічні адреси у вашій мережі. Відкрийте посилання, увімкніть Funnel —
        і крок завершиться сам.</p>
      <a class="button" href=${approve} target="_blank" rel="noopener">Дозволити Funnel у Tailscale</a>`
    : step.summary.startsWith("Вимкнено") ? html`<p class="small">API для Mini App отримає публічну HTTPS-адресу цього пристрою
        (Tailscale Funnel). Панель і ефір не публікуються; дані бачать лише користувачі бота.</p>
      <${ActionButton} busyText="Вмикаю…" onClick=${() => on(true)}>Увімкнути Mini App<//>`
    : html`<p class="small muted">${step.summary}</p>`}
  </div>`;
}

function Step({ step, index, mode }) {
  const [tone, label] = STATE[step.state] || STATE.unknown;
  // Після входу той самий рядок дає посилання на панель: без нього на сторінці налаштування далі нічого робити.
  const action = mode === "setup" && step.id === "tailscale";
  return html`<${Row} tone=${tone} icon=${html`<${Icon} name=${ICONS[step.id] || "check"} size=${18} />`}
    title=${`${index + 1}. ${step.title}`} text=${step.summary}>
    <${Chip} tone=${tone}>${label}<//>
  <//>
  ${action && html`<${TailscaleLogin} />`}
  ${mode !== "setup" && step.id === "telegram" && step.state !== "done" && html`<${TelegramSetup} step=${step} />`}
  ${mode !== "setup" && step.id === "database" && step.state === "todo" && html`<${DatabaseSetup} />`}
  ${mode !== "setup" && step.id === "model" && step.state === "todo" && html`<div class="setup-action" style="padding:2px 12px 6px"><${ModelLibrary} hint /></div>`}
  ${mode !== "setup" && step.id === "miniapp" && html`<${MiniappSetup} step=${step} />`}
  ${mode !== "setup" && step.id === "sound" && step.state !== "skip" && html`<${SoundSetup} open=${step.state !== "done"} />`}`;
}

export default function Setup({ mode = "panel" }) {
  const res = useResource("/api/setup", 15000);
  const s = res.data.value;
  if (!s) return html`<div class="data-page"><${Panel} title="Майстер першого ввімкнення">
    <p class="muted">${res.error.value ? `Стан недоступний. ${res.error.value.message}` : "Завантаження…"}</p><//></div>`;
  const counted = s.steps.filter(x => x.state !== "skip");
  const done = counted.filter(x => x.state === "done").length;
  return html`<div class="data-page">
    <${Panel} id="setup-status" class="storage-hero" title=${html`<${Icon} name="check" size=${18} />Майстер першого ввімкнення`}>
      <${Meter} label=${s.host} text=${`${done} з ${counted.length}`} share=${counted.length ? done / counted.length : 0}
        tone=${s.ready ? "" : "warn"} />
      <p class="muted small">${mode === "setup" ? "Режим налаштування: сторінка відкрита в домашній мережі, доки не підключено Tailscale. Решта кроків — у панелі."
        : s.ready ? "Усе налаштовано. Майстер лише показує стан і нічого не змінює."
        : "Кроки з позначкою «потрібно» ще не налаштовані. Дії кроків з'являтимуться тут."}</p>
      <div class="rows">${s.steps.map((step, i) => html`<${Step} key=${step.id + i} step=${step} index=${i} mode=${mode} />`)}</div>
    <//>
  </div>`;
}
