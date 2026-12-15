// «Огляд» — старт розмітки: скільки чекає розмітки, «без правок» сьогодні, коди доби; проблеми служб і «Потребує уваги» —
// лише коли є; ліворуч черги розмітки, якість за тиждень і події за добу, праворуч «Ефір зараз» із прослуховуванням.
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { navigate } from "../router.js";
import { useServerJob } from "../jobs.js";
import { ArmedButton, Chip, Dot, Panel, Pending, Row, note } from "../ui.js";
import { Icon } from "../icons.js";
import { ago, fix, num, storageSize } from "../format.js";
import { LATENCY, STATUS, handoff } from "../labels.js";
import { useHealth } from "../health.js";

const ATTENTION = "/api/attention";
const share = v => (v == null ? "—" : `${Math.round(v * 100)} %`);
const pctWer = v => `${(v * 100).toFixed(v < 0.1 ? 1 : 0)} %`;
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
// [ключ, назва, підказка, за добу]: без ролей — задача на весь архів; хибний текст і пропущене —
// помилки програми за 24 години (не завдання, тому без жовтого).
const QUEUES = [["no_roles", "Без ролей", "Розмічене мовлення без «Кому / Від»", false],
  ["false_text", "Хибний текст", "Помилки програми за 24 год: текст там, де мовлення немає", true],
  ["missed", "Пропущене", "Помилки програми за 24 год: мовлення, з якого тексту не вийшло", true]];
// Кільце частки «без правок»: заповнення — частка, колір — як у плитці.
function Ring({ value }) {
  const r = 22, c = 2 * Math.PI * r, part = value == null ? 0 : Math.max(0, Math.min(1, value));
  return html`<svg class="ov-ring" viewBox="0 0 56 56" aria-hidden="true">
    <circle cx="28" cy="28" r=${r} class="ov-ring-bg" /><circle cx="28" cy="28" r=${r} class="ov-ring-fg"
      style=${{ strokeDasharray: `${c * part} ${c}` }} transform="rotate(-90 28 28)" /></svg>`;
}
function Desk({ events }) {
  const w = useResource("/api/workdesk", 60000).data.value;
  if (!w) return html`<div class="ov-hero loading"></div>`;
  const q = w.queue || {}, waiting = q.radio_24h || 0;
  const byDay = Object.fromEntries((w.quality || []).map(d => [d.day, d]));
  const today = byDay[localDay()], yesterday = byDay[localDay(-1)];
  const day = w.codes?.day || "", codes = w.codes?.codes || [];
  const delta = today?.no_edits_share != null && yesterday?.no_edits_share != null ? Math.round((today.no_edits_share - yesterday.no_edits_share) * 100) : null;
  const total = events?.counts ? events.counts.reduce((a, b) => a + b, 0) : null;
  return html`<div class="ov-hero"><div class="ov-hero-half">
    <button type="button" class=${`ov-card ov-label${waiting ? " has" : ""}`} title=${waiting ? "Записи з позивним чи подією за добу, ще не розмічені. Клік — розмітити" : "Клік — «Розмітка»"}
      onClick=${() => openRecordings(waiting ? { view: "radio", period: "24" } : {})}>
      <span class="stat-label">Ефір за добу</span>
      ${waiting ? html`<span class="ov-label-main"><b class="ov-big">${num(waiting)}</b><span class="ov-label-what">чекають<br />розмітки</span></span>`
        : html`<span class="ov-label-main"><b class="ov-done">✓ Усе розмічено</b></span>`}
      <span class="stat-extra">${total != null && html`<span class="muted">${num(total)} подій</span>`}${total != null && waiting ? " · " : ""}${waiting ? html`<span class="ov-go">Розмітити →</span>` : ""}</span>
    </button>
    <${Queues} /></div><div class="ov-hero-half">
    <button type="button" class="ov-card ov-quality" title="Фрази, де текст збігся з еталоном слово в слово. Клік — аналіз якості" onClick=${() => navigate("quality")}>
      <span class="stat-label">Без правок сьогодні</span>
      <span class="ov-q-row"><b class="ov-big">${share(today?.no_edits_share)}</b>
        ${delta != null && html`<span class=${`ov-delta ${delta > 0 ? "up" : delta < 0 ? "down" : ""}`} title="Різниця з учорашньою часткою">${delta > 0 ? "▲" : delta < 0 ? "▼" : "="} ${Math.abs(delta)}</span>`}
        ${today?.wer_final != null && html`<span class="ov-wer" title=${`Частка слів з помилкою у підсумковому тексті (WER) сьогодні${yesterday?.wer_final != null ? `; вчора ${pctWer(yesterday.wer_final)}` : ""}`}>
          <small>WER</small><b>${pctWer(today.wer_final)}</b></span>`}
        <${Ring} value=${today?.no_edits_share} /></span>
      <span class="stat-extra">${[today ? `${num(today.no_edits)} з ${num(today.records)}` : "сьогодні ще не розмічено",
        yesterday ? `вчора ${share(yesterday.no_edits_share)}` : ""].filter(Boolean).join(" · ")}</span>
    </button>
    <button type="button" class=${`ov-card ov-codes${codes.length ? "" : " warn"}`} title="Коди поточної доби (змінюються о 20:00). Клік — сторінка кодів" onClick=${() => navigate("codes")}>
      <span class="stat-label">Коди доби ${day ? `${day.slice(8, 10)}.${day.slice(5, 7)}` : ""}</span>
      ${codes.length ? html`<b class="ov-codes-list">${codes.map(code => html`<span key=${code}>${code}</span>`)}</b><span class="ov-codes-until">до ${w.codes.period?.[1] || ""}</span>`
        : html`<b class="ov-codes-missing">Не внесено</b><span class="stat-extra">Внести →</span>`}
    </button>
  </div></div>`;
}

// ---------- Стан: лише проблеми (той самий список, що в шапці; health.js) ----------
function Problems() {
  const { items } = useHealth();
  // Усе гаразд — і так видно в шапці; рядок лише для проблем.
  if (!items.length) return null;
  return html`<div class="ov-health warn" id="health" role="status">
    <span class="ov-health-sum">Потребує уваги</span>
    ${items.map(i => html`<button type="button" key=${i.key} class=${`ov-health-item ${i.tone}`} title=${i.title || ""} disabled=${!i.go} onClick=${i.go}>
      <${Dot} tone=${i.tone} /><span>${i.label}</span><b>${i.value}</b></button>`)}
  </div>`;
}

// ---------- Ефір зараз: останні фрази з прослуховуванням і переходом до розмітки ----------
const pad2 = n => String(n).padStart(2, "0");
const isPhrase = i => i.text && (["ready", "ready_fallback"].includes(i.status) || i.fix_id || i.reference !== null);
// Кожен позивний (назва з номером) — свій сталий відтінок: розмову видно оком.
const HUES = ["#b8ef86", "#8cc4ff", "#f5b78a", "#c3a8ff", "#6fdcc4", "#f0d878", "#ff9fb4", "#9fe0ff"];
const hueOf = key => { let h = 0; for (const ch of key) h = (h * 31 + ch.charCodeAt(0)) >>> 0; return HUES[h % HUES.length]; };
// Позивні фрази разом із номером після назви («Клен 12»).
function callsigns(text, spans) {
  return (spans || []).filter(s => s.kind === "callsign").map(s => {
    const tail = /^\s\d{1,4}\b/.exec(text.slice(s.end));
    return { start: s.start, end: s.end + (tail ? tail[0].length : 0) };
  });
}
function marked(text, spans) {
  const out = []; let at = 0;
  const calls = callsigns(text, spans);
  const all = [...calls.map(c => ({ ...c, kind: "callsign" })), ...(spans || []).filter(s => s.kind !== "callsign")].sort((a, b) => a.start - b.start);
  for (const s of all) {
    if (s.start < at) continue;
    const part = text.slice(s.start, s.end);
    out.push(text.slice(at, s.start), s.kind === "callsign"
      ? html`<b class="tk-callsign" style=${{ color: hueOf(part.toLowerCase()) }}>${part}</b>` : html`<b class=${`tk-${s.kind}`}>${part}</b>`);
    at = s.end;
  }
  out.push(text.slice(at));
  return out;
}
// Хто в ефірі: позивні серед останніх фраз, найчастіші першими.
function onAir(items) {
  const count = new Map();
  for (const i of items) for (const c of callsigns(i.text || "", i.spans)) {
    const name = i.text.slice(c.start, c.end), key = name.toLowerCase();
    count.set(key, { name, n: (count.get(key)?.n || 0) + 1 });
  }
  return [...count.values()].sort((a, b) => b.n - a.n).slice(0, 8);
}
// Чи правили текст: еталон відрізняється від підсумку програми (без регістру, пробілів і розділових знаків).
const bare = t => (t || "").toLowerCase().replace(/[.,!?;:«»"'’()\-–—]/g, " ").replace(/\s+/g, " ").trim();
const edited = i => i.reference != null && bare(i.reference) !== bare(i.final_text);
// Рівень фрази: шкала −60…−10 dBFS; тихіше −45 — слабкий сигнал.
const level = db => (db == null ? null : Math.max(0, Math.min(1, (db + 60) / 50)));
const gapText = s => (s >= 3600 ? `${Math.round(s / 3600)} год` : `${Math.round(s / 60)} хв`);
function Live({ active, day }) {
  const [all, setAll] = useState(() => localStorage.getItem("radio345:live-all") === "1");
  const r = useResource("/api/live?limit=40", 5000).data.value;
  const [playing, setPlaying] = useState(null);
  const audio = useRef(null), seen = useRef(null);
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
  // Нові рядки спалахують; перше завантаження — без спалаху.
  const fresh = new Set(items && seen.current ? items.filter(i => !seen.current.has(i.id)).map(i => i.id) : []);
  useEffect(() => { if (items) seen.current = new Set(items.map(i => i.id)); });
  const who = day?.length ? day.map(c => ({ name: c.name.replace(/^\p{Ll}/u, ch => ch.toUpperCase()), n: c.count })) : items ? onAir(items) : [];
  return html`<section class="panel ov-live">
    <div class="panel-head"><h2><span class="live-beacon" aria-hidden="true"></span>Ефір зараз</h2>
      <button type="button" class=${`chip-toggle${all ? "" : " on"}`} aria-pressed=${!all} title="Ховати записи без тексту (шум, порожні)" onClick=${toggle}>лише фрази</button></div>
    ${who.length > 0 && html`<div class="ov-who" title=${day?.length ? "Позивні подій за 24 години: скільки подій з кожним" : "Позивні серед показаних фраз, найчастіші першими"}>
      ${who.map(c => html`<span key=${c.name} class="ov-who-chip" style=${{ "--hue": hueOf(c.name.toLowerCase()) }}><i></i>${c.name}<b>${c.n}</b></span>`)}</div>`}
    <div class="ov-live-list">
      ${!items ? html`<${Pending} path="/api/live?limit=40" lines=${6} />`
        : !items.length ? html`<p class="muted small">${all ? "Записів ще немає." : "Серед останніх записів фраз немає — зніміть «лише фрази», щоб побачити все."}</p>`
        : items.map((i, n) => { const at = new Date(i.created * 1000), done = i.reference !== null, on = playing === i.id, lv = level(i.rms_dbfs);
          const gap = n > 0 ? items[n - 1].created - i.created : 0;
          return html`${gap >= 120 && html`<div key=${`gap-${i.id}`} class="ov-live-gap"><span>тиша ${gapText(gap)}</span></div>`}
          <div key=${i.id} class=${`ov-live-row${done ? " done" : ""}${on ? " playing" : ""}${fresh.has(i.id) ? " fresh" : ""}`}>
            <button type="button" class="ov-play" aria-label=${on ? "Пауза" : "Прослухати"} title=${on ? "Пауза" : "Прослухати"} onClick=${() => play(i.id)}>${on ? "❚❚" : "▶"}</button>
            <time>${pad2(at.getHours())}:${pad2(at.getMinutes())}<small>:${pad2(at.getSeconds())}</small>${lv != null && html`<span class=${`ov-lv${i.rms_dbfs < -45 ? " weak" : ""}`} title=${`Рівень фрази: ${Math.round(i.rms_dbfs)} dBFS${i.rms_dbfs < -45 ? " — слабкий сигнал" : ""}`}><i style=${{ width: `${Math.max(8, lv * 100)}%` }}></i></span>`}</time>
            <span class="ov-live-text">${i.text ? marked(i.text, i.spans) : html`<i class="muted">без тексту</i>`}</span>
            ${done ? (edited(i) ? html`<span class="ov-live-done edited" title="Розмічено: текст правили">✎</span>`
                : html`<span class="ov-live-done" title="Розмічено: прийнято без правок">✓</span>`)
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
  return html`<div class="ov-queues">${QUEUES.map(([key, label, title, day]) => html`<button type="button" key=${key} title=${`${title}. Клік — відкрити в «Розмітці»`}
    class=${`ov-q-tile${q[key] ? (day ? " err" : " has") : ""}`} onClick=${() => openRecordings({ view: key, period: day ? "24" : "" })}>
    <span class="stat-label">${label}</span><b>${q[key] ? num(q[key]) : "✓ 0"}</b></button>`)}</div>`;
}
function Week() {
  const w = useResource("/api/workdesk", 60000).data.value;
  if (!w) return null;
  const byDay = Object.fromEntries((w.quality || []).map(d => [d.day, d]));
  const week = Array.from({ length: 7 }, (_, i) => byDay[localDay(i - 6)] || { day: localDay(i - 6) });
  const any = week.some(d => d.records);
  // Лінія WER поверх стовпчиків, вісь перевернута: як і стовпчики, вгору — краще (WER менший).
  // Шкала до найбільшого значення тижня (не менше 20 %).
  const wers = week.map(d => (d.records && d.wer_final != null ? d.wer_final : null)), top = Math.max(0.2, ...wers.filter(v => v != null));
  const points = wers.map((v, i) => (v == null ? null : `${i + 0.5},${(v / top) * 100}`)).filter(Boolean).join(" ");
  return html`<${Panel} title="Без правок за тиждень" actions=${html`<span class="ov-legend">${points && html`<span class="ov-legend-wer" title="Лінія WER перевернута: вище — менше помилок, як і в стовпчиках">WER ↓</span>`}<button type="button" class="link-button small" onClick=${() => navigate("quality")}>Якість →</button></span>`}>
    ${any ? html`<div class="ov-week">
      ${points && html`<svg class="ov-week-wer" viewBox="0 0 7 100" preserveAspectRatio="none" aria-hidden="true"><polyline points=${points} /></svg>`}
      ${week.map(d => html`<div key=${d.day} class=${`ov-week-day${d.day === localDay() ? " today" : ""}`}
        title=${d.records ? `${num(d.no_edits)} з ${num(d.records)} без правок${d.wer_final != null ? ` · WER ${pctWer(d.wer_final)}` : ""}` : "немає розмітки"}>
        <span class="ov-week-val">${d.records ? share(d.no_edits_share) : ""}</span>
        <span class="ov-week-bar"><i style=${{ height: d.records ? `${Math.max(4, d.no_edits_share * 100)}%` : "2px" }} class=${d.records ? "" : "zero"}></i></span>
        <span class="ov-week-label">${dayLabel(d.day)}</span></div>`)}</div>`
      : html`<p class="muted small">Цього тижня розміченого мовлення ще немає — частка з’явиться після першої розмітки.</p>`}
  <//>`;
}

// ---------- Події: за 24 години стовпчиками або тиждень тепловою картою ----------
const WEEKDAY = ["нд", "пн", "вт", "ср", "чт", "пт", "сб"];
function Events({ series, week }) {
  const [mode, setMode] = useState(() => localStorage.getItem("radio345:events-mode") || "day");
  if (!series?.counts) return null;
  const pick = next => { setMode(next); try { localStorage.setItem("radio345:events-mode", next); } catch (_) { /* приватне вікно */ } };
  const counts = series.counts, max = Math.max(1, ...counts);
  const total = counts.reduce((a, b) => a + b, 0);
  const showWeek = mode === "week" && week?.counts;
  const wmax = showWeek ? Math.max(1, ...week.counts.flat()) : 1;
  const wtotal = showWeek ? week.counts.flat().reduce((a, b) => a + b, 0) : 0;
  const toggle = html`<span class="ov-seg" role="group" aria-label="Період">
    <button type="button" class=${mode === "day" ? "on" : ""} aria-pressed=${mode === "day"} onClick=${() => pick("day")}>24 год</button>
    <button type="button" class=${mode === "week" ? "on" : ""} aria-pressed=${mode === "week"} onClick=${() => pick("week")}>тиждень</button></span>`;
  return html`<${Panel} title=${html`<${Icon} name="wave" size=${18} />Події`} actions=${html`<span class="head-note" title=${showWeek ? `Усього за тиждень ${num(wtotal)}` : `Усього ${num(total)} подій; найбільше за годину — ${num(max)}`}>
      ${showWeek ? `${num(wtotal)} за тиждень` : `${num(total)} · пік ${num(max)}/год`}</span>${toggle}`}>
    ${showWeek ? html`<div class="ov-heat" role="img" aria-label="Події за тиждень по годинах">
        ${week.counts.map((row, d) => { const day = new Date(`${week.days[d]}T12:00`);
          return html`<div class="ov-heat-row" key=${week.days[d]}><span class=${`ov-heat-day${d === 6 ? " today" : ""}`}>${d === 6 ? "сьог." : WEEKDAY[day.getDay()]}</span>
            ${row.map((v, h) => html`<i key=${h} title=${`${week.days[d].slice(8, 10)}.${week.days[d].slice(5, 7)} ${pad2(h)}:00 — ${v}`}
              style=${{ opacity: v ? 0.25 + 0.75 * (v / wmax) : 1 }} class=${v ? "" : "zero"}></i>`)}</div>`; })}
        <div class="ov-heat-row axis"><span></span>${Array.from({ length: 24 }, (_, h) => html`<b key=${h}>${h % 6 === 0 ? pad2(h) : ""}</b>`)}</div>
      </div>`
    : html`<div class="ov-events" role="img" aria-label="Події за годинами">
      <div class="ov-ev-bars">
        ${counts.map((value, i) => {
          const hh = String(new Date((series.start + i * 3600) * 1000).getHours()).padStart(2, "0");
          return html`<span key=${i} class=${`ov-ev-bar${i === counts.length - 1 ? " now" : ""}`} title=${`${hh}:00 — ${value}`}><i style=${{ height: value ? `${Math.max(4, (value / max) * 100)}%` : "2px" }} class=${value ? "" : "zero"}></i></span>`;
        })}
      </div>
      <div class="ov-ev-axis">${counts.map((_, i) => html`<span key=${i}>${i % 3 === 0 ? String(new Date((series.start + i * 3600) * 1000).getHours()).padStart(2, "0") : ""}</span>`)}</div>
    </div>`}
  <//>`;
}

// ---------- Стан пристрою одним рядком (згорнутий заголовок «Технічного») ----------
// Біти vcgencmd get_throttled: 0 — недонапруга зараз, 2 — частоту знижено зараз, 16/18 — траплялося від увімкнення.
function power(bits) {
  if (bits == null) return null;
  if (bits & 0x1) return ["bad", "недонапруга", "Живлення просіло зараз: перевірте блок живлення й кабель"];
  if (bits & 0x4) return ["bad", "частоту знижено", "Процесор зараз сам знижує частоту (перегрів або живлення)"];
  if (bits & 0x50000) return ["warn", "була недонапруга", "Від увімкнення живлення просідало або частота знижувалась"];
  return ["ok", "живлення в нормі", "Недонапруги й зниження частоти від увімкнення не було"];
}
function DeviceLine({ ready }) {
  const r = useResource("/api/devices", 30000).data.value;
  const dev = r?.[r?.self];
  if (!dev?.reachable) return html`<span class="ov-dev-name">${r?.self === "pi" ? "Pi" : "Пристрій"}</span><span class="muted">стан недоступний</span>`;
  // Тунель Mini App вмикають за потреби — вимкнений не рахується.
  const procs = Object.entries(dev.processes || {}).filter(([n, p]) => n !== "tunnel" || p.alive).map(([, p]) => p), on = procs.filter(p => p.alive).length;
  const t = dev.temp_c, load = dev.load != null && dev.cpus ? dev.load / dev.cpus : null;
  const mem = dev.mem_total && dev.mem_available != null ? 1 - dev.mem_available / dev.mem_total : null;
  const pw = power(dev.throttled), lat = ready?.total_latency_s?.mean;
  const m = (label, value, tone = "", title = "") => value != null && html`<span class=${`ov-dev-m ${tone}`} title=${title}>${label && html`<small>${label}</small>`}${value}</span>`;
  return html`<span class="ov-dev-name">${r.self === "pi" ? "Pi" : "Mac"}</span>
    ${m("служби", `${on}/${procs.length}`, on < procs.length ? "warn" : "ok", "Скільки служб працює")}
    ${t != null && m("", `${fix(t, 0)} °C`, t >= 80 ? "bad" : t >= 70 ? "warn" : "", "Температура процесора; від 85 °C частота знижується")}
    ${load != null && m("навант.", `${fix(dev.load, 1)} / ${dev.cpus}`, load >= 0.9 ? "warn" : "",
      `Середнє навантаження за хвилину (load average): скільки процесів працюють або чекають процесора чи диска, на ${dev.cpus} ядра. Більше за число ядер — черга`)}
    ${mem != null && m("RAM", `${Math.round(mem * 100)} %`, mem >= 0.9 ? "bad" : mem >= 0.8 ? "warn" : "", `Зайнято; доступно ${storageSize(dev.mem_available)}`)}
    ${m("", storageSize(dev.disk_free), dev.disk_free < 2 * 1024 ** 3 ? "warn" : "", "Вільно на диску")}
    ${lat != null && m("текст", `${fix(lat, 1)} с`, lat >= 10 ? "warn" : "", "Середній час від кінця фрази до готового тексту в цьому запуску")}
    ${dev.uptime_s != null && m("", ago(dev.uptime_s).split(" ")[0] + " " + ago(dev.uptime_s).split(" ")[1], "", `Від увімкнення: ${ago(dev.uptime_s)}`)}
    ${pw && pw[0] !== "ok" && html`<span class=${`ov-dev-m pill ${pw[0]}`} title=${pw[2]}>${pw[1]}</span>`}`;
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
    <summary><span class="ov-dev"><${DeviceLine} ready=${ready} /></span><span class="ov-tech-more">технічне</span></summary>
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
    <${Desk} events=${data?.events_by_hour} />
    <${Problems} />
    <${Attention} />
    <div class="ov-grid">
      <div class="ov-col">
        <${Week} />
        ${data && html`<${Events} series=${data.events_by_hour} week=${data.events_week} />`}
        ${data && html`<${Tech} data=${data} />`}
      </div>
      <${Live} active=${active} day=${data?.callsigns_day} />
    </div>
  </div>`;
}
