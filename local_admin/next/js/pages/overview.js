// «Огляд»: що потребує уваги, робочий стіл (якість сьогодні, черги розмітки, коди доби), стан служб,
// якість по днях, події за добу й «Ефір зараз». Рядки стрічки мають ключі: оновлення не зупиняє програвання.
import { html, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { navigate } from "../router.js";
import { useServerJob } from "../jobs.js";
import { ArmedButton, Chip, Dot, Empty, Panel, Row, StatTile, note } from "../ui.js";
import { Icon } from "../icons.js";
import { ago, fix, now, num } from "../format.js";
import { LATENCY, STATUS, handoff } from "../labels.js";

const ATTENTION = "/api/attention";
const share = v => (v == null ? "—" : `${Math.round(v * 100)} %`);
const localDay = (shift = 0) => { const d = new Date(); d.setDate(d.getDate() + shift);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const dayLabel = day => (day === localDay() ? "сьогодні" : `${day.slice(8, 10)}.${day.slice(5, 7)}`);

// Архів із чітко заданими фільтрами: попередній пошук чи вид не ховають потрібне.
function openRecordings({ view = "", period = "", search = "" } = {}) {
  const params = Object.fromEntries(Object.entries({ kind: view, period, q: search }).filter(([, v]) => v));
  navigate("recordings", { params });
}

// ---------- Потребує уваги ----------
// Одна група «noise» містить два законні призначення — окремі кнопки для шуму й галюцинацій.
function reviewOptions(g) {
  const names = { short_garbage: "Переглянути шум", blacklist: "Переглянути галюцинації" };
  const lines = g.lines || [];
  const lists = Object.keys(names).filter(type => lines.some(line => line.list === type));
  if (g.kind !== "noise" || lists.length < 2 || lines.some(line => !names[line.list])) return [{ title: "Переглянути", suggestion: g }];
  return lists.map(type => {
    const selected = lines.filter(line => line.list === type);
    return { title: `${names[type]} (${selected.length})`, suggestion: { ...g, target: `texts:${type}`, lines: selected } };
  });
}
function openTarget(target) {
  const [view, list] = target.split(":");
  if (view === "recordings" && list) return openRecordings({ search: list.split(",").join(", ") });
  navigate(view, { params: list ? { list } : {} });
}
// Пропозицію не зберігаємо: редактор відкривається з рядками як чернеткою, власник бачить і зберігає сам.
function review(g) {
  if (g.kind === "pattern" || g.target === "texts:phrase_patterns") {
    const lines = (g.lines || []).filter(line => line.list === "phrase_patterns").map(line => line.line);
    if (!lines.length) throw new Error("У пропозиції немає рядка шаблону. Оновіть «Потребує уваги» й спробуйте ще раз.");
    handoff.value = { kind: "enable-patterns", list: "phrase_patterns", lines };
    return openTarget("texts:phrase_patterns");
  }
  if (g.lines?.length) {
    const list = g.lines[0].list;
    if (!list || g.lines.some(line => line.list !== list)) throw new Error("У пропозиції є рядки для різних списків. Оновіть «Потребує уваги» й спробуйте ще раз.");
    if (g.target === "dictionaries") {
      if (list !== "callsigns" || g.lines.some(line => !line.callsign || !line.number)) throw new Error("У пропозиції немає рядка словника позивних. Оновіть «Потребує уваги» й спробуйте ще раз.");
      handoff.value = { kind: "dictionary-insert", list, lines: g.lines };
      return openTarget(`dictionaries:${list}`);
    }
    handoff.value = { kind: "list-insert", list, lines: g.lines };
    return openTarget(`texts:${list}`);
  }
  openTarget(g.target);
}

function Attention() {
  const a = useResource(ATTENTION, 15000).data.value;
  useResource(a?.suggestions_pending ? ATTENTION : null, 6000);   // після правки перевірка йде у фоні кілька секунд
  const sync = useServerJob({ kind: "sync_events", start: () => request("/api/suggestions/sync-events", "POST"),
    onDone: r => { note(`Події: оновлено ${r.updated}, без змін ${r.same}, видалено ${r.hidden}, помилок ${r.failed}.`); refresh(ATTENTION); } });
  if (!a) return null;
  const safe = fn => () => { try { fn(); } catch (error) { note(error.message); } };
  const items = [];
  const item = (key, tone, icon, title, text, actions) => items.push(html`<${Row} key=${key} tone=${tone}
    icon=${html`<${Icon} name=${icon} size=${18} />`} title=${title} text=${text}><span class="row-actions">${actions}</span><//>`);
  const go = (label, fn, cls = "ghost small-button") => html`<button type="button" class=${cls} onClick=${safe(fn)}>${label}</button>`;
  if (a.lab_running) item("lab", "warn", "power", "Іде черга тестів лабораторії", "приймач на цей час зупинено, ефір не слухається",
    go("Переглянути", () => navigate("experiments")));
  if (a.codes_missing) item("codes", "warn", "code", `Не внесено коди доби ${a.codes_day.split("-").reverse().slice(0, 2).join(".")}`,
    "діють з 20:00 попереднього дня", go("Внести", () => navigate("codes"), "small-button accent-button"));
  if (a.telegram_failed) item("tg", "bad", "telegram", "Правки не дійшли в Telegram", `після всіх спроб: ${a.telegram_failed}`,
    go("Служби", () => navigate("system", { anchor: "telegram" })));
  for (const g of a.suggestions || []) {
    const options = reviewOptions(g);
    const learning = { approval: "needs_approval", conflict: "conflict" }[g.kind];
    const open = learning ? () => navigate("learning", { params: { filter: learning } }) : () => review(options[0].suggestion);
    const dismiss = async () => {
      const r = await request("/api/suggestions/dismiss", "POST", { kind: g.kind });
      note(`Позначено як переглянуті: ${r.dismissed}. Повернути можна в «Налаштування» → «Перевірки».`);
      await refresh(ATTENTION);
    };
    const mute = async () => {
      await request("/api/suggestions/mute", "POST", { kind: g.kind, muted: true });
      note(`«${g.title}» більше не перевіряється. Увімкнути — у «Налаштування» → «Перевірки».`);
      await refresh(ATTENTION);
    };
    const examples = `${g.examples.join("; ")}${g.count > g.examples.length ? "…" : ""}`;
    item(g.kind, g.new || learning ? "warn" : "new", "check",
      html`${g.title} <${Chip} tone=${g.new ? "warn" : ""}>${g.count}${g.new ? ` · нових ${g.new}` : ""}<//>`,
      html`${examples}${g.hint && html`<small class="attention-hint">${g.hint}</small>`}`,
      html`${go(options[0].title, open, "small-button accent-button")}
        ${options.slice(1).map(o => go(o.title, () => review(o.suggestion)))}
        ${g.kind === "ref_event" && html`<button type="button" class="ghost small-button" disabled=${sync.active} onClick=${sync.run}>${sync.active ? "Оновлюю…" : "Оновити всі"}</button>`}
        <${ArmedButton} class="ghost small-button" question="Точно?" onConfirm=${dismiss}>✓ Готово<//>
        <${ArmedButton} class="ghost small-button" question="Не перевіряти?" onConfirm=${mute}>Не перевіряти<//>`);
  }
  if (!items.length) return null;
  return html`<article class="panel attention-panel" id="attention">
    <div class="panel-head"><h2><${Icon} name="check" size=${18} />Потребує уваги</h2><span class="head-note">${items.length}</span></div>
    <div class="rows">${items}</div>
  </article>`;
}

// ---------- Робочий стіл ----------
function Workdesk() {
  const w = useResource("/api/workdesk", 60000).data.value;
  if (!w) return html`<div class="ov-desk loading"></div>`;
  const byDay = Object.fromEntries((w.quality || []).map(d => [d.day, d]));
  const today = byDay[localDay()], yesterday = byDay[localDay(-1)];
  const q = w.queue || {};
  const queue = (label, count, extra, view, period, title) => html`<${StatTile} label=${label} value=${num(count ?? 0)} extra=${extra}
    tone=${count ? "queue" : "quiet"} title=${title} onClick=${() => openRecordings({ view, period })} />`;
  const day = w.codes?.day || "", dayText = day ? `${day.slice(8, 10)}.${day.slice(5, 7)}` : "";
  const codes = w.codes?.codes?.length;
  return html`<div class="ov-desk">
    <${StatTile} main label="Без правок сьогодні" value=${share(today?.no_edits_share)} bar=${today ? today.no_edits_share : null}
      extra=${[today ? `${num(today.no_edits)} з ${num(today.records)}` : "ще не розмічено", yesterday ? `вчора ${share(yesterday.no_edits_share)}` : ""].filter(Boolean).join(" · ")}
      title="Фрази сьогоднішнього ефіру, де текст збігся з еталоном слово в слово. Клік — якість по днях" onClick=${() => navigate("quality")} />
    ${queue("Ефір без розмітки", q.radio_24h, "за 24 год", "radio", "24", "Записи з позивним чи подією за добу, ще не розмічені")}
    ${queue("Без ролей", q.no_roles, "мовлення", "no_roles", "", "Розмічене мовлення без «Кому / Від»")}
    ${queue("Хибний текст", q.false_text, "на шумі", "false_text", "", "Програма дала текст там, де мовлення немає")}
    ${queue("Пропущене", q.missed, "мовлення", "missed", "", "Мовлення, з якого тексту не вийшло")}
    <${StatTile} label=${`Коди доби ${dayText}`} value=${codes ? w.codes.codes.join(" · ") : "не внесено"}
      extra=${codes ? `до ${w.codes.period?.[1] || ""}` : "внести →"} tone=${codes ? "codes" : "warn"}
      title="Коди поточної доби (змінюються о 20:00). Клік — сторінка кодів" onClick=${() => navigate("codes")} />
  </div>`;
}

// ---------- Стан служб одним рядком ----------
const RECEIVER = { listening: ["ok", "слухає"], paused: ["warn", "пауза"], stopped: ["bad", "зупинено"], offline: ["bad", "не працює"] };
function Health({ data }) {
  const d = data.diagnostics || {}, g = d.gauges || {}, state = data.receiver;
  const age = d.updated_at ? now() - d.updated_at : null;
  const fresh = age !== null && age <= 120 && (state === "listening" || state === "paused");
  const health = !fresh ? "unknown" : g["asr.health"] || (g["workers.transcriber_alive"] === false ? "failing" : "ok");
  const sync = data.telegram_sync || {};
  const backup = data.backups?.[0], backupAge = backup ? now() - backup.created : null;
  const tg = !fresh ? (sync.exhausted ? "bad" : "") : g["workers.telegram_alive"] === false || sync.exhausted ? "bad" : sync.pending ? "warn" : "ok";
  const items = [
    ["Приймач", (RECEIVER[state] || ["", state || "—"])[1], RECEIVER[state]?.[0] || "", d.started_at ? `сесія ${ago(now() - d.started_at)}` : "немає даних сесії", () => navigate("system")],
    ["Розпізнавання", { ok: "працює", stuck: "зависло", failing: "помилки", unknown: "немає даних" }[health] || health,
      health === "ok" ? "ok" : health === "unknown" ? "" : "bad", fresh ? "" : "приймач не надсилає свіжих метрик", () => navigate("system", { anchor: "workers" })],
    ["Метрики", age === null ? "—" : `${ago(age)} тому`, age === null ? "" : age > 120 ? "warn" : "ok", "оновлюються кожні ~30 с", () => navigate("sessions")],
    ["Telegram", !fresh ? "немає даних" : g["workers.telegram_alive"] === false ? "потік зупинено" : "працює", tg,
      `правок у черзі: ${num(sync.pending)}${sync.exhausted ? ` · не вдалося: ${sync.exhausted}` : ""}`, () => navigate("system", { anchor: "telegram" })],
    ["Копія бази", backupAge === null ? "немає" : `${ago(backupAge)} тому`, backupAge === null ? "bad" : backupAge > 30 * 3600 ? "warn" : "ok",
      `${data.backups?.length || 0} автоматичних`, () => navigate("backups")],
  ];
  const problems = items.filter(i => i[2] === "warn" || i[2] === "bad").map(i => i[0]);
  return html`<div class=${`ov-health ${problems.length ? "warn" : "ok"}`} role="status">
    <span class="ov-health-sum" title=${problems.join(", ")}>${problems.length ? `Не все гаразд: ${problems.length}` : "Усі служби працюють"}</span>
    ${items.map(([label, value, tone, detail, go]) => html`<button type="button" key=${label} class=${`ov-health-item ${tone}`} title=${detail} onClick=${go}>
      <${Dot} tone=${tone} /><span>${label}</span><b>${value}</b></button>`)}
  </div>`;
}

// ---------- Якість по днях і події за добу ----------
function QualityDays() {
  const days = useResource("/api/workdesk", 60000).data.value?.quality;
  return html`<${Panel} title=${html`<${Icon} name="quality" size=${18} />Без правок по днях`}
    actions=${html`<button type="button" class="link-button small" onClick=${() => navigate("quality")}>Аналіз →</button>`}>
    ${!days ? html`<p class="muted small">Завантаження…</p>` : !days.length ? html`<p class="muted">Розмічених записів мовлення за тиждень немає.</p>`
      : html`<div class="ov-days">${[...days].reverse().map(d => html`<div key=${d.day} class=${`ov-day${d.day === localDay() ? " today" : ""}`}
          title=${`Без правок: ${num(d.no_edits)} з ${num(d.records)}`}>
          <span class="ov-day-name">${dayLabel(d.day)}</span>
          <span class="ov-day-track"><i style=${`width:${Math.max(2, d.no_edits_share * 100)}%`}></i></span>
          <b>${share(d.no_edits_share)}</b>
          <span class="ov-day-meta">${num(d.records)} фраз · пропущено ${share(d.missed_share)} · WER ${share(d.wer_final)}</span>
        </div>`)}</div>`}
  <//>`;
}

function Events({ series }) {
  if (!series?.counts) return null;
  const counts = series.counts, max = Math.max(1, ...counts), W = 720, H = 150, pad = 26, bw = (W - pad) / counts.length;
  const total = counts.reduce((a, b) => a + b, 0);
  return html`<${Panel} title=${html`<${Icon} name="wave" size=${18} />Події за 24 години`} actions=${html`<span class="head-note">усього ${num(total)}</span>`}>
    <svg class="ov-events" viewBox=${`0 0 ${W} ${H + 22}`} role="img" aria-label="Події за годинами">
      <defs><linearGradient id="ov-bar" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#b8ef86" /><stop offset="1" stop-color="#5e9a63" /></linearGradient></defs>
      ${[0.5, 1].map(f => html`<line key=${f} class="ov-grid" x1=${pad} x2=${W} y1=${H - f * (H - 12)} y2=${H - f * (H - 12)} />`)}
      <text class="ov-axis" x="0" y="16">${max}</text>
      ${counts.map((value, i) => {
        const h = value ? Math.max(3, (value / max) * (H - 12)) : 0;
        const hour = new Date((series.start + i * 3600) * 1000).getHours(), hh = String(hour).padStart(2, "0");
        return html`<g key=${i}>
          ${value ? html`<rect class="ov-bar" x=${pad + i * bw + 2} y=${H - h} width=${Math.max(2, bw - 4)} height=${h} rx="3"><title>${hh}:00 — ${value}</title></rect>`
            : html`<rect class="ov-bar-empty" x=${pad + i * bw + 2} y=${H - 2} width=${Math.max(2, bw - 4)} height="2" rx="1" />`}
          ${i % 3 === 0 && html`<text class="ov-axis" x=${pad + i * bw + bw / 2} y=${H + 17} text-anchor="middle">${hh}</text>`}
        </g>`;
      })}
    </svg>
  <//>`;
}

// ---------- Технічне: сегменти, затримки, надійність (згорнуто) ----------
function Tech({ data }) {
  const d = data.diagnostics || {}, c = d.counters || {}, g = d.gauges || {}, ready = d.asr_latency?.ready || {};
  const rows = Object.entries(c).filter(([k]) => k.startsWith("asr.outcome.")).map(([k, v]) => [k.slice(12), v]);
  if (c["vad.short_discarded"]) rows.push(["short", c["vad.short_discarded"]]);
  rows.sort((a, b) => (a[0] === "ready" ? -1 : b[0] === "ready" ? 1 : b[1] - a[1]));
  const total = rows.reduce((s, [, v]) => s + v, 0) || 1;
  const retries = c["asr.whisper_retry"] || 0, recovered = c["asr.whisper_retry_recovered"] || 0;
  const latency = Object.entries(LATENCY).filter(([key]) => ready[key]);
  const flag = (v, tone = "bad") => (v ? tone : "ok");
  const health = [
    ["Втрачено аудіокадрів", g["audio.frames_dropped"] ?? 0, flag(g["audio.frames_dropped"])],
    ["Втрачено сегментів", g["audio.segments_dropped"] ?? 0, flag(g["audio.segments_dropped"])],
    ["Пік черги сегментів", g["asr.segment_queue_peak"] ?? 0, ""],
    ["Розриви циклу під час приймання", c["receiver.suspensions"] || 0, flag(c["receiver.suspensions"], "warn")],
    ["Перевідкриття мікрофона", c["audio.stream_stalls"] || 0, flag(c["audio.stream_stalls"], "warn")],
    ["Перезапуски Whisper", c["workers.transcriber_restarted"] || 0, flag(c["workers.transcriber_restarted"])],
    ["Черга Telegram", g["telegram.queue_depth"] ?? 0, ""],
    ["Голосові без доставки", c["telegram.voice_exhausted"] || 0, flag(c["telegram.voice_exhausted"])],
    ["Резервні копії з помилкою", c["backup.failed"] || 0, flag(c["backup.failed"])],
  ];
  return html`<details class="ov-tech panel">
    <summary><${Icon} name="code" size=${16} />Технічне: сегменти, затримки, черги й надійність</summary>
    <div class="ov-tech-grid">
      <section><h3>Що сталося із сегментами <span class="muted small">поточний запуск</span></h3>
        ${rows.length ? html`<div class="funnel">${rows.map(([status, value]) => html`<div class="funnel-row" key=${status}>
            <span>${STATUS[status] || status}</span><span class="funnel-track"><i class=${`st-${status}`} style=${`width:${(value / total) * 100}%`}></i></span><b>${num(value)}</b></div>`)}</div>
          <p class="muted small">Усього ${num(total)} · розпізнано ${Math.round(((c["asr.outcome.ready"] || 0) / total) * 100)}%${retries
            ? ` · другий шанс Whisper: ${num(retries)}, текст відновлено ${num(recovered)}` : ""}</p>`
          : html`<p class="muted small">Сегментів у цьому запуску ще немає.</p>`}
      </section>
      <section><h3>Затримки розпізнавання <span class="muted small">с</span></h3>
        ${latency.length ? html`<table class="compact"><thead><tr><th></th><th class="num">Середня</th><th class="num">p95</th><th class="num">Макс.</th><th class="num">N</th></tr></thead>
          <tbody>${latency.map(([key, label]) => { const m = ready[key]; return html`<tr key=${key}><td>${label}</td><td class="num">${fix(m.mean)}</td>
            <td class="num">${fix(m.recent_p95)}</td><td class="num">${fix(m.max)}</td><td class="num">${num(m.count)}</td></tr>`; })}</tbody></table>`
          : html`<p class="muted small">Ще немає розпізнаних фраз у цьому запуску.</p>`}
      </section>
      <section><h3>Черги й надійність</h3>
        <dl class="tech">${health.map(([label, value, tone]) => html`<dt key=${label}>${label}</dt><dd class=${tone === "bad" ? "bad-text" : tone === "warn" ? "warn-text" : ""}>${num(value)}</dd>`)}</dl>
      </section>
    </div>
  </details>`;
}

// ---------- Ефір зараз ----------
const LIVE_TONE = { ready: "ok", ready_fallback: "ok", low_confidence: "warn", blacklist: "warn",
  garbage: "warn", short_garbage: "warn", bare_callsign: "warn", dictionary_echo: "warn", empty_text: "", whisper_error: "bad" };
const PHRASES_KEY = "radio345:live-phrases";
const pad2 = n => String(n).padStart(2, "0");

function LiveRow({ item }) {
  const [playing, setPlaying] = useState(false);
  const at = new Date(item.created * 1000), text = item.final_text || item.rejected_text || item.raw_text;
  const tone = LIVE_TONE[item.status] ?? "";
  return html`<div class=${`live-row ${tone}`}>
    <span class="live-time"><b>${pad2(at.getHours())}:${pad2(at.getMinutes())}</b><small>:${pad2(at.getSeconds())}</small></span>
    <div class="live-body">
      <p class=${text ? "live-phrase" : "live-phrase empty"}>${text || "тексту немає"}</p>
      <div class="live-meta">
        <${Chip} tone=${tone}>${STATUS[item.status] || item.status}<//>
        ${item.fix_id && html`<span class="live-sent" title="Надіслано в Telegram">✈ ${item.fix_id.startsWith("db:") ? `№${item.fix_id.slice(3)}` : ""}</span>`}
        ${item.reference !== null && html`<span class="live-done" title="Розмічено">✓ розмічено</span>`}
      </div>
      ${playing && html`<audio controls autoplay src=${`/api/recordings/${item.id}/audio`}></audio>`}
    </div>
    <span class="live-actions">
      ${!playing && html`<button type="button" class="icon-button ghost" title="Прослухати" aria-label="Прослухати" onClick=${() => setPlaying(true)}>▶</button>`}
      <button type="button" class="ghost small-button" title="Відкрити запис в архіві" aria-label="Розмітити" onClick=${() => openRecordings({ search: item.id.slice(0, 8) })}><span class="open-text">Розмітити </span>→</button>
    </span>
  </div>`;
}

function Live() {
  const [phrases, setPhrases] = useState(() => { try { return localStorage.getItem(PHRASES_KEY) === "on"; } catch (_) { return false; } });
  const r = useResource(`/api/live?limit=${phrases ? 50 : 30}`, 5000).data.value;
  const toggle = e => {
    const on = e.currentTarget.checked;
    setPhrases(on);
    try { localStorage.setItem(PHRASES_KEY, on ? "on" : "off"); } catch (_) { /* лише сесія */ }
  };
  // «Лише фрази» — без «Кхм», коротких хибних фрагментів тощо.
  const items = !r ? null : phrases ? r.items.filter(i => ["ready", "ready_fallback"].includes(i.status) || i.fix_id || i.reference !== null) : r.items;
  return html`<article class="panel ov-live">
    <div class="panel-head"><h2><span class="live-beacon"></span>Ефір зараз</h2>
      <label class="live-filter" title="Ховати «Кхм», короткі хибні фрагменти й інше, з чого не вийшло фрази">
        <input type="checkbox" checked=${phrases} onChange=${toggle} /> лише фрази</label></div>
    ${r?.skipped_quiet > 0 && html`<p class="muted small live-note">ще ${r.skipped_quiet} тихих чи закоротких не показано</p>`}
    <div class="live-feed">
      ${!items ? html`<p class="muted small">Завантаження…</p>`
        : !items.length ? html`<${Empty}>${phrases ? "Серед останніх записів фраз немає — зніміть «лише фрази», щоб побачити все."
          : "Записів ще немає. Щойно приймач щось почує, фраза з’явиться тут."}<//>`
        : items.map(item => html`<${LiveRow} key=${item.id} item=${item} />`)}
    </div>
  </article>`;
}

export default function Overview() {
  const data = useResource("/api/overview", 10000).data.value;
  return html`<div class="overview-page">
    <${Attention} />
    <${Workdesk} />
    ${data && html`<${Health} data=${data} />`}
    <div class="ov-split">
      <div class="ov-left">
        <${QualityDays} />
        ${data && html`<${Events} series=${data.events_by_hour} />`}
        ${data && html`<${Tech} data=${data} />`}
      </div>
      <${Live} />
    </div>
  </div>`;
}
