// «Огляд» — старт розмітки: скільки чекає розмітки, «без правок» сьогодні, коди доби; проблеми служб і «Потребує уваги» —
// лише коли є; ліворуч черги розмітки, якість за тиждень і події за добу, праворуч «Ефір зараз» із прослуховуванням.
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { navigate } from "../router.js";
import { useServerJob } from "../jobs.js";
import { ArmedButton, Chip, Dot, Panel, Row, note } from "../ui.js";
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
  // Коди доби й недоставлені правки Telegram — на картці кодів і в рядку проблем вище, тут не дублюються.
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

// ---------- Розмітка, якість, коди доби ----------
const QUEUES = [["no_roles", "Без ролей", "Розмічене мовлення без «Кому / Від»"], ["false_text", "Хибний текст", "Програма дала текст там, де мовлення немає"],
  ["missed", "Пропущене", "Мовлення, з якого тексту не вийшло"]];
function Desk() {
  const w = useResource("/api/workdesk", 60000).data.value;
  if (!w) return html`<div class="ov-hero loading"></div>`;
  const q = w.queue || {}, waiting = q.radio_24h || 0;
  const byDay = Object.fromEntries((w.quality || []).map(d => [d.day, d]));
  const today = byDay[localDay()], yesterday = byDay[localDay(-1)];
  const week = Array.from({ length: 7 }, (_, i) => byDay[localDay(i - 6)] || { day: localDay(i - 6) });
  const day = w.codes?.day || "", codes = w.codes?.codes || [];
  return html`<div class="ov-hero">
    <section class="ov-card ov-label">
      <span class="stat-label">Ефір за добу</span>
      ${waiting ? html`<div class="ov-label-main"><b class="ov-big">${num(waiting)}</b><span class="ov-label-what">чекають<br />розмітки</span>
          <button type="button" class="accent-button" title="Записи з позивним чи подією за добу, ще не розмічені"
            onClick=${() => openRecordings({ view: "radio", period: "24" })}>Розмітити →</button></div>`
        : html`<div class="ov-label-main"><b class="ov-done">✓ Усе розмічено</b></div>`}
    </section>
    <button type="button" class="ov-card ov-quality" title="Фрази, де текст збігся з еталоном слово в слово. Клік — аналіз якості" onClick=${() => navigate("quality")}>
      <span class="stat-label">Без правок сьогодні</span>
      <span class="ov-q-row"><b class="ov-big">${share(today?.no_edits_share)}</b></span>
      <span class="stat-extra">${[today ? `${num(today.no_edits)} з ${num(today.records)}` : "сьогодні ще не розмічено",
        yesterday ? `вчора ${share(yesterday.no_edits_share)}` : ""].filter(Boolean).join(" · ")}</span>
    </button>
    <button type="button" class=${`ov-card ov-codes${codes.length ? "" : " warn"}`} title="Коди поточної доби (змінюються о 20:00). Клік — сторінка кодів" onClick=${() => navigate("codes")}>
      <span class="stat-label">Коди доби ${day ? `${day.slice(8, 10)}.${day.slice(5, 7)}` : ""}</span>
      ${codes.length ? html`<b class="ov-codes-list">${codes.join(" · ")}</b><span class="stat-extra">до ${w.codes.period?.[1] || ""}</span>`
        : html`<b class="ov-codes-missing">Не внесено</b><span class="stat-extra">Внести →</span>`}
    </button>
  </div>`;
}

// ---------- Лише проблеми служб (приймач і так видно у шапці) ----------
function Problems({ data }) {
  const d = data.diagnostics || {}, g = d.gauges || {}, state = data.receiver;
  const age = d.updated_at ? now() - d.updated_at : null;
  const fresh = age !== null && age <= 120 && (state === "listening" || state === "paused");
  const health = !fresh ? "unknown" : g["asr.health"] || (g["workers.transcriber_alive"] === false ? "failing" : "ok");
  const sync = data.telegram_sync || {};
  const backup = data.backups?.[0], backupAge = backup ? now() - backup.created : null;
  const items = [];
  if (health !== "ok" && health !== "unknown") items.push(["Розпізнавання", { stuck: "зависло", failing: "помилки" }[health] || health, "bad", () => navigate("system", { anchor: "workers" })]);
  if (state === "listening" && age !== null && age > 120) items.push(["Метрики", `не оновлювались ${ago(age)}`, "warn", () => navigate("sessions")]);
  if (fresh && g["workers.telegram_alive"] === false) items.push(["Telegram", "потік зупинено", "bad", () => navigate("telegram")]);
  else if (sync.exhausted) items.push(["Telegram", `не дійшло правок: ${sync.exhausted}`, "bad", () => navigate("telegram")]);
  if (backupAge === null || backupAge > 30 * 3600) items.push(["Копія бази", backupAge === null ? "немає" : `${ago(backupAge)} тому`, backupAge === null ? "bad" : "warn", () => navigate("backups")]);
  if (!items.length) return null;
  return html`<div class="ov-health warn" role="status">
    <span class="ov-health-sum">Не все гаразд</span>
    ${items.map(([label, value, tone, go]) => html`<button type="button" key=${label} class=${`ov-health-item ${tone}`} onClick=${go}>
      <${Dot} tone=${tone} /><span>${label}</span><b>${value}</b></button>`)}
  </div>`;
}

// ---------- Ефір зараз: останні фрази з прослуховуванням і переходом до розмітки ----------
const pad2 = n => String(n).padStart(2, "0");
const isPhrase = i => i.text && (["ready", "ready_fallback"].includes(i.status) || i.fix_id || i.reference !== null);
function marked(text, spans) {
  const out = []; let at = 0;
  for (const s of spans || []) {
    if (s.start < at) continue;
    out.push(text.slice(at, s.start), html`<b class=${`tk-${s.kind}`}>${text.slice(s.start, s.end)}</b>`);
    at = s.end;
  }
  out.push(text.slice(at));
  return out;
}
function Live({ active }) {
  const [all, setAll] = useState(() => localStorage.getItem("radio345:live-all") === "1");
  const r = useResource("/api/live?limit=40", 5000).data.value;
  const [playing, setPlaying] = useState(null);
  const audio = useRef(null);
  useEffect(() => () => audio.current?.pause(), []);
  useEffect(() => { if (!active) audio.current?.pause(); }, [active]);
  function play(id) {
    if (playing === id && audio.current && !audio.current.paused) { audio.current.pause(); return; }
    audio.current?.pause();
    const a = new Audio(`/api/recordings/${id}/audio`);
    a.onplay = () => setPlaying(id); a.onpause = a.onended = () => setPlaying(p => (p === id ? null : p));
    a.onerror = () => { setPlaying(null); note("Аудіо цього запису недоступне."); };
    audio.current = a; a.play().catch(() => {});
  }
  const toggle = () => { const next = !all; setAll(next); try { localStorage.setItem("radio345:live-all", next ? "1" : "0"); } catch (_) { /* приватне вікно */ } };
  const items = r ? r.items.filter(i => all || isPhrase(i)).slice(0, 30) : null;
  return html`<section class="panel ov-live">
    <div class="panel-head"><h2><span class="live-beacon" aria-hidden="true"></span>Ефір зараз</h2>
      <button type="button" class=${`chip-toggle${all ? "" : " on"}`} aria-pressed=${!all} title="Ховати записи без тексту (шум, порожні)" onClick=${toggle}>лише фрази</button></div>
    <div class="ov-live-list">
      ${!items ? html`<p class="muted small">Завантаження…</p>`
        : !items.length ? html`<p class="muted small">${all ? "Записів ще немає." : "Серед останніх записів фраз немає — зніміть «лише фрази», щоб побачити все."}</p>`
        : items.map(i => { const at = new Date(i.created * 1000), done = i.reference !== null, on = playing === i.id;
          return html`<div key=${i.id} class=${`ov-live-row${done ? " done" : ""}${on ? " playing" : ""}`}>
            <button type="button" class="ov-play" aria-label=${on ? "Пауза" : "Прослухати"} title=${on ? "Пауза" : "Прослухати"} onClick=${() => play(i.id)}>${on ? "❚❚" : "▶"}</button>
            <time>${pad2(at.getHours())}:${pad2(at.getMinutes())}<small>:${pad2(at.getSeconds())}</small></time>
            <span class="ov-live-text">${i.text ? marked(i.text, i.spans) : html`<i class="muted">без тексту</i>`}</span>
            ${done ? html`<span class="ov-live-done" title="Розмічено">✓</span>`
              : html`<button type="button" class="link-button ov-live-open" title="Відкрити запис у «Розмітці»" onClick=${() => openRecordings({ search: i.id.slice(0, 8) })}>Розмітити →</button>`}
          </div>`; })}
    </div>
  </section>`;
}

// ---------- Черги розмітки й якість за тиждень ----------
function Queues() {
  const w = useResource("/api/workdesk", 60000).data.value;
  if (!w) return null;
  const q = w.queue || {};
  return html`<div class="ov-queues">${QUEUES.map(([key, label, title]) => html`<button type="button" key=${key} title=${`${title}. Клік — відкрити в «Розмітці»`}
    class=${`ov-q-tile${q[key] ? " has" : ""}`} onClick=${() => openRecordings({ view: key })}>
    <span class="stat-label">${label}</span><b>${q[key] ? num(q[key]) : "✓ 0"}</b></button>`)}</div>`;
}
function Week() {
  const w = useResource("/api/workdesk", 60000).data.value;
  if (!w) return null;
  const byDay = Object.fromEntries((w.quality || []).map(d => [d.day, d]));
  const week = Array.from({ length: 7 }, (_, i) => byDay[localDay(i - 6)] || { day: localDay(i - 6) });
  const any = week.some(d => d.records);
  return html`<${Panel} title="Без правок за тиждень" actions=${html`<button type="button" class="link-button small" onClick=${() => navigate("quality")}>Якість →</button>`}>
    ${any ? html`<div class="ov-week">${week.map(d => html`<div key=${d.day} class=${`ov-week-day${d.day === localDay() ? " today" : ""}`}
        title=${d.records ? `${num(d.no_edits)} з ${num(d.records)} без правок` : "немає розмітки"}>
        <span class="ov-week-val">${d.records ? share(d.no_edits_share) : ""}</span>
        <span class="ov-week-bar"><i style=${{ height: d.records ? `${Math.max(4, d.no_edits_share * 100)}%` : "2px" }} class=${d.records ? "" : "zero"}></i></span>
        <span class="ov-week-label">${dayLabel(d.day)}</span></div>`)}</div>`
      : html`<p class="muted small">Цього тижня розміченого мовлення ще немає — частка з’явиться після першої розмітки.</p>`}
  <//>`;
}

// ---------- Події за добу ----------
function Events({ series }) {
  if (!series?.counts) return null;
  const counts = series.counts, max = Math.max(1, ...counts);
  const total = counts.reduce((a, b) => a + b, 0);
  return html`<${Panel} title=${html`<${Icon} name="wave" size=${18} />Події за 24 години`} actions=${html`<span class="head-note">усього ${num(total)} · найбільше ${num(max)} за годину</span>`}>
    <div class="ov-events" role="img" aria-label="Події за годинами">
      <div class="ov-ev-bars">
        ${counts.map((value, i) => {
          const hh = String(new Date((series.start + i * 3600) * 1000).getHours()).padStart(2, "0");
          return html`<span key=${i} class="ov-ev-bar" title=${`${hh}:00 — ${value}`}><i style=${{ height: value ? `${Math.max(4, (value / max) * 100)}%` : "2px" }} class=${value ? "" : "zero"}></i></span>`;
        })}
      </div>
      <div class="ov-ev-axis">${counts.map((_, i) => html`<span key=${i}>${i % 3 === 0 ? String(new Date((series.start + i * 3600) * 1000).getHours()).padStart(2, "0") : ""}</span>`)}</div>
    </div>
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

export default function Overview({ active }) {
  const data = useResource("/api/overview", 10000).data.value;
  return html`<div class="overview-page">
    <${Desk} />
    ${data && html`<${Problems} data=${data} />`}
    <${Attention} />
    <div class="ov-grid">
      <div class="ov-col">
        <${Queues} />
        <${Week} />
        ${data && html`<${Events} series=${data.events_by_hour} />`}
        ${data && html`<${Tech} data=${data} />`}
      </div>
      <${Live} active=${active} />
    </div>
  </div>`;
}
