// «Архів → Записи»: перелік, фільтри й редактор розмітки.
// Широкий екран — редактор ліворуч, перелік праворуч на висоту вікна. Телефон — перелік, тап відкриває запис
// на весь екран із «‹ › » між записами. Перелік сам не перемальовується (щоб не загубити чернетки й аудіо):
// нові записи видно на кнопці «Оновити».
import { html, signal, useEffect, useMemo, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { useResource } from "../store.js";
import { navigate } from "../router.js";
import { narrow } from "../media.js";
import { StatTile, note } from "../ui.js";
import { archiveDrafts } from "../badges.js";
import { STATUS } from "../labels.js";
import { num, pct } from "../format.js";
import { CATEGORY_KEYS, Editor, ROW_KIND, TelegramRecall, heardOf } from "../archive/editor.js";
import { SPEEDS, prefs, setPrefs } from "../archive/player.js";

const TODO_VIEWS = ["radio", "speech", "filtered"];
const VIEWS = [
  ["Розмітка — ще не розмічені, нові першими", [["radio", "Ефір: є позивний або подія"], ["speech", "Інше мовлення (часто розмови в кімнаті)", true],
    ["deferred", "Очікують розпізнавання", true], ["filtered", "Шум і короткі (відсіяне програмою)", true]]],
  ["Перегляд", [["reviewed", "Розмічені (останні першими)"], ["miniapp", "Правки з Mini App"], ["captured", "Записано під час тестів (разом з обробленими)", true],
    ["telegram", "Надіслано в Telegram"], ["all", "Усі записи"]]],
  ["Перевірити — помилки програми й неповна розмітка", [["false_text", "Хибний текст на шумі"], ["missed", "Пропущене мовлення (тексту не вийшло)"],
    ["no_roles", "Мовлення без ролей"], ["unclear", "Нерозбірливі"]]],
];
const VIEW_SHORT = { radio: "Ефір", person: "Правки людини", speech: "Інше мовлення", filtered: "Відсіяне", reviewed: "Розмічені", miniapp: "Mini App",
  telegram: "Telegram", all: "Усі", false_text: "Хибний текст", missed: "Пропущене", no_roles: "Без ролей", unclear: "Нерозбірливі",
  deferred: "Очікують", captured: "Тести" };
const PERIODS = [["", "увесь час"], ["today", "сьогодні"], ["yesterday", "вчора"], ["daybefore", "позавчора"], ["24", "останні 24 год"]];
const ORDERS = [["new", "нові першими"], ["old", "давні першими"], ["doubtful", "сумнівні першими"], ["unreviewed", "нерозмічені першими"]];
const MARKS = [["todo", "●", "нове", "Запис ще не розмічено"], ["done", "✓", "розмічено", "Розмічено й збережено"],
  ["remarks", "▌", "зауваження", "Є зауваження до оформлення або незбережена чернетка"], ["conflict", "⚠", "суперечність", "Мовлення без тексту або шум із текстом"],
  ["miniapp", "✎", "Mini App", "Текст правили в Mini App"], ["telegram", "✈", "Telegram", "Повідомлення надіслано в Telegram"]];
const VIEW_KEY = "radio345:archive-view";
const DAYS_BACK = { today: 0, yesterday: 1, daybefore: 2 };
const midnight = back => { const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() - back); return Math.floor(d.getTime() / 1000); };
const share = v => (v == null ? "—" : `${Math.round(v * 100)} %`);
const pad = n => String(n).padStart(2, "0");

function savedView() {
  try {
    const saved = JSON.parse(localStorage.getItem(VIEW_KEY) || "{}");
    if (saved.view === "recent") saved.view = "reviewed";
    return saved;
  } catch (_) { return {}; }
}
function query(f, offset, limit) {
  const p = new URLSearchParams({ offset: String(offset), order: f.order });
  const edits = f.view.startsWith("person:") ? f.view.slice(7) : "";
  p.set("view", edits ? "all" : f.view);
  if (limit) p.set("limit", String(limit));
  if (f.selection) p.set("selection", f.selection);
  if (f.period) {
    p.set("since", String(f.period in DAYS_BACK ? midnight(DAYS_BACK[f.period]) : Math.floor(Date.now() / 1000) - Number(f.period) * 3600));
    if (DAYS_BACK[f.period] > 0) p.set("until", String(midnight(DAYS_BACK[f.period] - 1)));
  }
  if (f.q) p.set("q", f.q);
  if (edits) p.set("edits", edits);
  return `/api/recordings?${p}`;
}
const recordConfidence = d => {
  const values = (d.whisper_segments || []).map(s => s.avg_logprob).filter(v => typeof v === "number");
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
};

// ---------- Шапка: головна мета, сьогоднішня робота, WER, скільки в списку ----------
function Summary({ summary, total, filters, clearSearch }) {
  if (!summary) return html`<div class="stat-row archive-tiles loading"></div>`;
  const q = summary.quality, speech = q.final_text.reviewed_speech || 0;
  const all = speech && typeof summary.no_edits === "number" ? summary.no_edits / speech : null;
  const todaySpeech = summary.speech_today || 0, clean = todaySpeech ? summary.no_edits_today / todaySpeech : all;
  const qt = summary.quality_today, hasToday = qt?.final_text?.wer != null && qt?.raw_text?.wer != null;
  const before = hasToday ? qt.raw_text.wer : q.raw_text.wer, after = hasToday ? qt.final_text.wer : q.final_text.wer;
  const delta = before != null && after != null ? after - before : null;
  return html`<div class="stat-row archive-tiles">
    <${StatTile} main label=${todaySpeech ? "Без правок сьогодні" : "Без правок"} value=${share(clean)} bar=${clean}
      extra=${[todaySpeech ? `${num(summary.no_edits_today)} з ${num(todaySpeech)}` : "", all == null ? "" : `за весь час ${share(all)}`].filter(Boolean).join(" · ")}
      title="Фрази, де підсумковий текст збігся з еталоном слово в слово — головна мета розпізнавання. Сьогодні — за днем запису." />
    <${StatTile} label="Сьогодні" value=${num(summary.reviewed_today)} extra=${`усього ${num(summary.reviewed)}`} title="Записів розмічено сьогодні" />
    <${StatTile} label=${hasToday ? "WER сьогодні до → після" : "WER до → після"} value=${`${pct(before)} → ${pct(after)}`}
      tone=${delta == null ? "" : delta <= 0 ? "ok" : "bad"}
      extra=${delta == null ? "" : `обробка: ${delta <= 0 ? "−" : "+"}${Math.abs(delta * 100).toFixed(1).replace(".", ",")} п.п.`}
      title="Частка помилкових слів: сирий текст Whisper → після обробки. Крупно — сьогоднішній ефір; підказка — за весь час." />
    <${StatTile} label="У списку" value=${num(total)} extra=${VIEW_SHORT[filters.view.startsWith("person:") ? "person" : filters.view] || ""} />
    ${filters.q && html`<div class="stat-tile search-tile"><span class="stat-label">Пошук</span><span class="stat-value">«${filters.q}»</span>
      <button type="button" class="link-button small" onClick=${clearSearch}>✕ зняти</button></div>`}
  </div>`;
}

// ---------- Рядок переліку ----------
function RecordingRow({ item, state, active, view, doubtful, onOpen }) {
  const at = new Date(item.created * 1000), today = at.toDateString() === new Date().toDateString();
  const d = item.data || {}, s = state || {};
  const reference = s.reference !== undefined ? s.reference : item.reference;
  const label = s.label !== undefined ? s.label : item.label;
  const heard = (d.raw_text || "").trim();
  const editing = s.dirty;
  const text = editing ? s.text || "—" : reference ?? (heard || "Whisper: порожньо — варто прослухати");
  const speechy = ["speech", "unclear"].includes(label);
  const conflict = reference != null && (speechy ? !(reference || "").trim() : Boolean((reference || "").trim()));
  const done = s.done ?? item.reference !== null;
  const event = /^db:(\d+)$/.exec(d.fix_id || ""), dur = d.signal?.duration_s;
  const meta = [item.corrections?.length ? "✎" : "", typeof dur === "number" ? `${dur.toFixed(1).replace(".", ",")} с` : "", event ? `№${event[1]}` : "", d.fix_id ? "✈" : "",
    item.reviewed_at && ["reviewed", "miniapp"].includes(view) ? `✓ ${new Date(item.reviewed_at * 1000).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}` : ""]
    .filter(Boolean).join(" · ");
  const cls = ["rec-row", active && "active", done ? "done" : "todo", editing && "dirty", s.remarks && "has-remarks", conflict && "conflict",
    reference == null && !heard && "empty", doubtful && "doubtful"].filter(Boolean).join(" ");
  return html`<div class=${cls} role="button" tabindex="0" data-id=${item.id} onClick=${() => onOpen(item.id)}
    onKeyDown=${e => { if (e.key === "Enter") onOpen(item.id); }}
    title=${conflict ? (speechy ? "Позначено мовлення, але тексту немає" : "Позначено без мовлення, але є текст") : doubtful ? "Whisper не впевнений — найімовірніше, текст треба правити" : ""}>
    <div class="rec-row-head">
      <span class="row-time"><b>${pad(at.getHours())}:${pad(at.getMinutes())}</b><small>:${pad(at.getSeconds())}</small>${!today && html`<small class="row-day">${pad(at.getDate())}.${pad(at.getMonth() + 1)}</small>`}</span>
      <span class="row-kind">${reference != null ? ROW_KIND[label] || label : STATUS[item.status] || item.status}</span>
      <span class="row-meta">${meta}</span>
    </div>
    <div class=${editing || reference != null ? "row-text" : "row-text heard"}>${text}</div>
  </div>`;
}

const ORDER_OK = o => (["new", "doubtful", "old", "unreviewed"].includes(o) ? o : "");

export default function Recordings({ params, active }) {
  const initial = useMemo(() => {
    const saved = savedView();
    return { view: params.kind || (params.q || params.selection ? "all" : saved.view || "radio"), period: params.period ?? (params.q ? "" : saved.period || ""),
      order: ORDER_OK(params.order) || ORDER_OK(saved.order) || "new", q: params.q || "", selection: params.selection || "" };
  }, []);
  const [filters, setFilters] = useState(initial);
  const [search, setSearch] = useState(initial.q);
  const [page, setPage] = useState({ items: [], total: 0, views: {}, editors: [], confidence: null, offset: 0, loaded: false });
  const [summary, setSummary] = useState(null);
  const [activeId, setActiveId] = useState(null);
  const [opened, setOpened] = useState(() => new Set());
  const [phoneOpen, setPhoneOpen] = useState(false);
  const [fresh, setFresh] = useState(false);
  const [mark, setMark] = useState(null);
  const [loading, setLoading] = useState(false);
  const codes = useResource("/api/daily-codes", 300000).data.value;
  const rowStates = useMemo(() => signal({}), []);
  const controllers = useRef(new Map());
  const baseline = useRef(null);
  const [undo, setUndo] = useState([]);
  const pageRef = useRef(page), activeRef = useRef(activeId), filtersRef = useRef(filters);
  pageRef.current = page; activeRef.current = activeId; filtersRef.current = filters;

  const dirtyIds = () => Object.entries(rowStates.peek()).filter(([, s]) => s.dirty).map(([id]) => id);
  const seq = useRef(0);
  const loadSummary = () => request("/api/recordings/summary").then(setSummary, () => {});
  // asked — підтвердження відкинути чернетки вже отримано; summary — зведення від фільтра не залежить.
  async function load(reset, f = filtersRef.current, { asked = false, summary = true } = {}) {
    if (reset && !asked && dirtyIds().length && !confirm("Є незбережені зміни. Оновити список і відкинути їх?")) return false;
    const mine = ++seq.current;
    setLoading(reset ? "reset" : "more");
    if (summary) loadSummary();
    try {
      const offset = reset ? 0 : pageRef.current.offset;
      const list = await request(query(f, offset));
      if (mine !== seq.current) return false;   // фільтр уже змінили — відповідь застаріла
      if (reset) {
        controllers.current.clear(); rowStates.value = {}; archiveDrafts.value = 0;
        baseline.current = { key: JSON.stringify(f), total: list.total, first: list.items[0]?.id, shadow: list.items[0]?.shadow?.finished_at };
        setFresh(false);
        const first = list.items[0]?.id || null;
        setOpened(new Set(first ? [first] : [])); setActiveId(first);
      }
      setPage(prev => ({ items: reset ? list.items : [...prev.items, ...list.items.filter(i => !prev.items.some(p => p.id === i.id))], total: list.total,
        views: list.views || {}, editors: list.editors || [], confidence: list.confidence_low ?? null, offset: offset + list.items.length, loaded: true }));
      return true;
    } catch (error) { if (mine === seq.current) note(error.message); return false; } finally { if (mine === seq.current) setLoading(false); }
  }
  useEffect(() => { load(true); }, []);
  // Перехід з інших сторінок (пошук, «Огляд», «Люди») — нові фільтри.
  const paramsKey = JSON.stringify(params);
  const firstParams = useRef(paramsKey);
  useEffect(() => {
    if (paramsKey === firstParams.current) return;
    firstParams.current = paramsKey;
    const next = { ...filtersRef.current, view: params.kind || (params.q || params.selection ? "all" : filtersRef.current.view), period: params.period ?? "",
      order: ORDER_OK(params.order) || filtersRef.current.order, q: params.q || "", selection: params.selection || "" };
    setSearch(next.q); setFilters(next); load(true, next);
  }, [paramsKey]);
  // Фільтр застосовується одразу, список підтягується слідом (старий приглушено).
  function change(patch) {
    if (dirtyIds().length && !confirm("Є незбережені зміни. Оновити список і відкинути їх?")) return;
    const next = { ...filtersRef.current, ...patch };
    filtersRef.current = next;
    setFilters(next);
    try { localStorage.setItem(VIEW_KEY, JSON.stringify({ view: next.view, period: next.period, order: next.order })); } catch (_) { /* сесія */ }
    load(true, next, { asked: true, summary: false });
  }
  // Нові записи — на кнопці «Оновити», без перемальовування переліку.
  useEffect(() => {
    if (!active) return undefined;
    const timer = setInterval(async () => {
      const b = baseline.current;
      if (!b || document.visibilityState !== "visible") return;
      try {
        const p = await request(query(filtersRef.current, 0, 1));
        // Лічильники видів — щоб списки, де з’явилися записи, стали видимі без оновлення сторінки.
        setPage(prev => ({ ...prev, views: p.views || prev.views, editors: p.editors || prev.editors }));
        loadSummary();
        setFresh(p.total !== b.total || p.items[0]?.id !== b.first || p.items[0]?.shadow?.finished_at !== b.shadow);
      } catch (_) { /* наступного разу */ }
    }, 20000);
    return () => clearInterval(timer);
  }, [active]);
  useEffect(() => {
    const leave = e => { if (dirtyIds().length) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, []);

  const items = page.items;
  const doubtful = item => page.confidence != null && item.reference == null && (c => c != null && c < page.confidence)(recordConfidence(item.data || {}));
  function open(id, { play = false, scroll = true } = {}) {
    setOpened(prev => (prev.has(id) ? prev : new Set([...prev, id])));
    setActiveId(id);
    if (narrow.value) { setPhoneOpen(true); window.scrollTo({ top: 0 }); }
    else if (scroll) requestAnimationFrame(() => document.querySelector(`.rec-row[data-id="${id}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
    if (play) setTimeout(() => { const a = controllers.current.get(id)?.audio.current; if (a) { a.currentTime = 0; a.play().catch(() => {}); } }, 60);
  }
  const index = items.findIndex(i => i.id === activeId);
  function step(delta, play = false) {
    const next = items[index + delta];
    if (!next) { note(delta < 0 ? "Це перший запис у переліку." : page.offset < page.total ? "Це останній завантажений запис — натисніть «Показати ще»." : "Це останній запис у переліку."); return; }
    controllers.current.get(activeId)?.audio.current?.pause();
    open(next.id, { play });
  }

  // Зв'язок із редакторами: стан для рядків, збереження, скасування.
  const api = useMemo(() => ({
    state(id, s) {
      const prev = rowStates.peek()[id];
      rowStates.value = { ...rowStates.peek(), [id]: s };
      if (!prev || prev.dirty !== s.dirty) archiveDrafts.value = Object.values(rowStates.peek()).filter(x => x.dirty).length;
    },
    register(id, ctrl) { controllers.current.set(id, ctrl); },
    doubtful: item => doubtful(item),
    saved(id, { wasReviewed, advance }) {
      if (!wasReviewed && TODO_VIEWS.includes(filtersRef.current.view)) setPage(p => ({ ...p, offset: Math.max(0, p.offset - 1) }));
      if (!advance) return;
      const list = pageRef.current.items, at = list.findIndex(i => i.id === id);
      controllers.current.get(id)?.audio.current?.pause();
      const next = list.slice(at + 1).find(i => !(rowStates.peek()[i.id]?.done ?? i.reference !== null));
      if (!next) { note("Еталон збережено. На цій сторінці неперевірених записів більше немає — оновіть список або натисніть «Показати ще»."); return; }
      open(next.id, { play: prefs.peek().autoplay });
    },
    restored(id, unreviewed) {
      if (unreviewed && TODO_VIEWS.includes(filtersRef.current.view)) setPage(p => ({ ...p, offset: p.offset + 1 }));
      for (const c of controllers.current.values()) c.audio.current?.pause();
      open(id);
    },
    offerUndo(entry) { setUndo(u => [...u.slice(-9), entry]); },
    jumpDraft() { const id = dirtyIds()[0]; if (id) open(id); },
  }), [page.confidence]);

  async function undoLast() {
    const entry = undo.at(-1);
    if (!entry) return;
    setUndo(u => u.slice(0, -1));
    try { await entry.run(); note(`Розмітку «${entry.title}» скасовано.`); } catch (error) { note(`Не вдалося скасувати: ${error.message}`); }
  }
  // Плашка «Скасувати» живе 15 с після останньої швидкої розмітки.
  useEffect(() => { if (!undo.length) return undefined; const t = setTimeout(() => setUndo([]), 15000); return () => clearTimeout(t); }, [undo]);

  // Клавіші розмітки — лише на цій сторінці.
  useEffect(() => {
    if (!active) return undefined;
    function keys(event) {
      if (!pageRef.current.items.length) return;
      const typing = event.target.closest?.("textarea, input, select");
      const current = controllers.current.get(activeRef.current);
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); current?.submit(); return; }
      if (event.key === "Escape" && typing) {
        const inText = event.target.tagName === "TEXTAREA";
        event.target.blur();
        if (inText) current?.applyFormatting().then(changed => { if (changed) note("Оформлення виправлено автоматично (Esc)."); });
        return;
      }
      if ((event.metaKey || event.ctrlKey) && ["z", "я"].includes(event.key.toLowerCase()) && !typing && undo.length) { event.preventDefault(); undoLast(); return; }
      if (typing || event.metaKey || event.ctrlKey || event.altKey || !current) return;
      const audio = current.audio.current;
      if (event.key === " ") { event.preventDefault(); if (audio.paused) audio.play().catch(() => {}); else audio.pause(); }
      else if (Object.hasOwn(CATEGORY_KEYS, event.key)) {
        event.preventDefault();
        current.setCategory(CATEGORY_KEYS[event.key], true);
        if (CATEGORY_KEYS[event.key] === "speech") setTimeout(() => current.focusText());
      }
      else if (["j", "о", "ArrowDown"].includes(event.key)) { event.preventDefault(); step(1); }
      else if (["k", "л", "ArrowUp"].includes(event.key)) { event.preventDefault(); step(-1); }
      else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        if (event.shiftKey) return;
        event.preventDefault();
        if (!event.repeat) step(event.key === "ArrowRight" ? 1 : -1, true);
      }
      else if (["r", "к"].includes(event.key)) { audio.currentTime = 0; audio.play().catch(() => {}); }
      else if (["]", "ї", "[", "х"].includes(event.key)) {
        const at = Math.max(0, Math.min(SPEEDS.length - 1, SPEEDS.indexOf(prefs.peek().speed) + (["]", "ї"].includes(event.key) ? 1 : -1)));
        setPrefs({ speed: SPEEDS[at] }); note(`Швидкість відтворення: ${SPEEDS[at].replace(".", ",")}×`);
      }
      else if (event.key === "Enter") { event.preventDefault(); current.focusText(); }
    }
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  }, [active, activeId, items, undo]);
  // Після кліку на кнопку фокус знімається: пробіл і клавіші одразу керують плеєром.
  function blurButtons(event) {
    if (!event.target.closest?.("button")) return;
    setTimeout(() => { const el = document.activeElement; if (el && el !== document.body && el.tagName === "BUTTON") el.blur(); }, 0);
  }

  // Пігулки легенди: клік — такі записи першими (лише на екрані, серед завантажених).
  const states = rowStates.value;
  const test = {
    todo: i => !(states[i.id]?.done ?? i.reference !== null), done: i => states[i.id]?.done ?? i.reference !== null,
    remarks: i => states[i.id]?.remarks || states[i.id]?.dirty, conflict: i => { const r = states[i.id]?.reference ?? i.reference, l = states[i.id]?.label ?? i.label;
      return r != null && (["speech", "unclear"].includes(l) ? !r.trim() : Boolean(r.trim())); },
    miniapp: i => Boolean(i.corrections?.length), telegram: i => Boolean(i.data?.fix_id),
  };
  const ordered = mark ? [...items.filter(test[mark]), ...items.filter(i => !test[mark](i))] : items;

  // Вид: кількість за обраний період; рідкісні й порожні види приховані, крім обраного.
  const people = page.editors.map(p => [`person:${p.user_id}`, `Правки: ${p.name}${p.corrections ? ` (${p.corrections})` : ""}`, true]);
  const groups = [...VIEWS, ["Правки людей у Mini App", people]].map(([title, options]) => [title, options.filter(([value, , rare]) => {
    const count = page.views[value];
    return value === filters.view || (["speech", "captured"].includes(value) && count > 0) || (!rare && count !== 0);
  })]).filter(([, options]) => options.length);
  if (filters.view.startsWith("person:") && !people.some(p => p[0] === filters.view)) groups.push(["Правки людей у Mini App", [[filters.view, "Правки людини"]]]);

  const activeItem = items.find(i => i.id === activeId);
  const bar = html`<div class="archive-filters">
    <select aria-label="Що показати" value=${filters.view} onChange=${e => change({ view: e.currentTarget.value, selection: "" })}>
      ${groups.map(([title, options]) => html`<optgroup label=${title} key=${title}>${options.map(([value, text]) => html`<option key=${value} value=${value}>
        ${text}${typeof page.views[value] === "number" ? ` · ${page.views[value]}` : ""}</option>`)}</optgroup>`)}
    </select>
    <select aria-label="Період" value=${filters.period} onChange=${e => change({ period: e.currentTarget.value })}>
      ${PERIODS.map(([v, t]) => html`<option key=${v} value=${v}>${t}</option>`)}</select>
    <select aria-label="Порядок" title="Порядок записів у переліку" value=${filters.order} onChange=${e => change({ order: e.currentTarget.value })}>
      ${ORDERS.map(([v, t]) => html`<option key=${v} value=${v}>${t}</option>`)}</select>
    <input type="search" class="archive-search" placeholder="Пошук: ID, №події або текст" aria-label="Пошук записів" maxlength="200" value=${search}
      onInput=${e => { setSearch(e.currentTarget.value); if (!e.currentTarget.value && filters.q) change({ q: "" }); }}
      onKeyDown=${e => { if (e.key === "Enter") { e.preventDefault(); change({ q: search.trim() }); } }} />
  </div>`;
  const refreshButton = html`<button type="button" class=${`ghost small-button refresh-list${fresh ? " fresh" : ""}`} disabled=${loading} onClick=${() => load(true)}
    title="Оновити список. Автоматично перелік не перемальовується, щоб не загубити чернетки й аудіо.">${loading ? "Завантаження…" : fresh ? "● Є нові записи — оновити" : "⟳ Оновити"}</button>`;
  const list = html`<nav class="archive-list panel" aria-label="Записи">
    <div class="archive-list-head">
      <span class="legend">${MARKS.map(([key, sym, text, title]) => html`<button type="button" key=${key} class=${`lg-item lg-${key}${mark === key ? " on" : ""}`}
        aria-pressed=${mark === key} title=${`${title}. Клік — ці записи першими`} onClick=${() => setMark(m => (m === key ? null : key))}>${sym} ${text}</button>`)}</span>
      ${refreshButton}
    </div>
    <div class=${`rec-rows${loading === "reset" ? " stale" : ""}`} aria-busy=${loading}>
      ${!page.loaded ? html`<p class="muted small">Завантаження…</p>`
        : !items.length ? html`<p class="muted small">Порожньо.</p>`
        : ordered.map(item => html`<${RecordingRow} key=${item.id} item=${item} state=${states[item.id]} active=${item.id === activeId}
            view=${filters.view} doubtful=${doubtful(item)} onOpen=${id => open(id, { scroll: false })} />`)}
      ${page.offset < page.total && html`<button type="button" class="ghost wide more-button" disabled=${loading} onClick=${() => load(false)}>Показати ще · ${page.total - page.offset}</button>`}
    </div>
  </nav>`;
  // Порожній вид: одне зрозуміле повідомлення й переходи туди, де записи є (з кількістю).
  const others = VIEWS.flatMap(([, options]) => options).filter(([value]) => value !== filters.view && page.views[value] > 0)
    .sort((a, b) => (TODO_VIEWS.includes(b[0]) - TODO_VIEWS.includes(a[0])) || page.views[b[0]] - page.views[a[0]]).slice(0, 5);
  const currentTitle = VIEWS.flatMap(([, options]) => options).find(([value]) => value === filters.view)?.[1] || VIEW_SHORT[filters.view] || filters.view;
  const emptyState = html`<div class="archive-empty panel">
    <p><b>${filters.q ? `За «${filters.q}» нічого не знайдено` : TODO_VIEWS.includes(filters.view) ? "Тут усе розмічено" : "Тут записів немає"}</b>
      <span class="muted"> · ${currentTitle}${filters.period ? `, ${PERIODS.find(p => p[0] === filters.period)?.[1]}` : ""}</span></p>
    ${filters.q ? html`<p class="muted small">Шукайте за початком ID (від 4 знаків), №події або шматком тексту.</p>` : ""}
    <div class="empty-actions">
      ${filters.period && html`<button type="button" class="ghost small-button" onClick=${() => change({ period: "" })}>За весь час</button>`}
      ${others.map(([value, text]) => html`<button type="button" key=${value} class="ghost small-button" onClick=${() => change({ view: value, selection: "" })}>
        ${VIEW_SHORT[value] || text} · ${page.views[value]}</button>`)}
    </div>
  </div>`;
  const editors = html`<div class="rec-editors" onClick=${blurButtons}>
    ${items.filter(i => opened.has(i.id)).map(item => html`<${Editor} key=${item.id} item=${item} active=${item.id === activeId} codes=${codes} api=${api} />`)}
    ${page.loaded && !activeItem && (items.length ? html`<p class="muted empty-editor">Оберіть запис у переліку.</p>` : emptyState)}
  </div>`;
  const help = html`<details class="archive-help small"><summary>Як розмічати, клавіші й статистика</summary>
    <p class="muted keys">Клавіші: <kbd>Пробіл</kbd> грати / пауза · <kbd>1</kbd>–<kbd>3</kbd> тип (2 — одразу зберегти) · <kbd>Enter</kbd> до тексту ·
      <kbd>⌘/Ctrl+Enter</kbd> зберегти й далі · <kbd>J</kbd>/<kbd>K</kbd> або <kbd>↓</kbd>/<kbd>↑</kbd> наступний / попередній · <kbd>→</kbd>/<kbd>←</kbd> увімкнути наступний / попередній ·
      <kbd>R</kbd> з початку · <kbd>]</kbd>/<kbd>[</kbd> швидше / повільніше · <kbd>Esc</kbd> вийти з поля (і застосувати правки оформлення) · <kbd>⌘Z</kbd> скасувати швидку розмітку.</p>
    <p class="muted">Прослухайте запис і введіть почутий текст. Еталон мовлення для запису з подією стає й текстом події: оновлюються журнал і повідомлення в Telegram,
      правка йде в навчання правил — як у Mini App. «Ефір» — програма знайшла позивний або створила подію; «Інше мовлення» — Whisper щось почув (довше 2 с), але позивного немає;
      «Шум і короткі» — усе, що програма відсіяла. Ролі — «Кому / Від» біля позивного; не обрано — у фразі не вказано. Перевірені записи захищені від очищення.</p>
    <ul class="muted rules">
      <li>Пишіть усе, що чутно, по порядку, навіть якщо в записі кілька передач. Розділові знаки на оцінку не впливають.</li>
      <li>Кілька передач в одному записі — розділіть їх «/», а «Кому» й «Від» залиште порожніми.</li>
      <li>Частину не розібрати — позначте весь запис «Нерозбірливо» (текст можна записати, скільки чутно).</li>
      <li>Передача обрізана на краю запису — пишіть лише те, що чутно в самому записі.</li>
      <li>Шипіння, тріск рації, клавіатура та інші звуки без слів — «Без мовлення» (клавіша 2).</li>
      <li>Не вгадуйте: ролі вказуйте лише чуті в цьому записі.</li>
    </ul>
    ${summary && html`<p class="muted">Записів: ${num(Object.values(summary.statuses).reduce((a, b) => a + b, 0))} · перевірено: ${num(summary.reviewed)} ·
      WER Whisper: ${pct(summary.quality.raw_text.wer)} · WER виходу: ${pct(summary.quality.final_text.wer)} · мовлення без тексту: ${summary.missed_speech} ·
      без мовлення: ${summary.room ?? 0} (з хибним текстом: ${summary.false_text ?? 0}) · кілька передач: ${summary.multiple_messages ?? 0} з ${summary.speech_reviewed ?? 0} ·
      точність «кому»: ${pct(summary.roles?.recipient?.accuracy)} · «від кого»: ${pct(summary.roles?.sender?.accuracy)}.</p>`}
  </details>`;
  const undoBar = undo.length > 0 && html`<div class="undo-toast" role="status">
    <span>Позначено «${undo.at(-1).title}»${undo.length > 1 ? ` · і ще ${undo.length - 1}` : ""}</span>
    <button type="button" class="undo-button" onClick=${undoLast} title="Повернути запис, як був до цієї розмітки (⌘Z / Ctrl+Z)">↶ Скасувати</button>
    <i class="undo-bar" key=${undo.length}></i>
  </div>`;
  const summaryRaw = html`<${Summary} summary=${summary} total=${page.total} filters=${filters} clearSearch=${() => { setSearch(""); change({ q: "" }); }} />`;
  // Підсумок і фільтри — одна картка, як у старому архіві.
  const summaryNode = html`<div class="archive-top panel">${summaryRaw}${bar}</div>`;
  const selection = filters.selection && html`<p class="selection-note">Показано вибірку зі «Згадок».
    <button type="button" class="link-button small" onClick=${() => change({ selection: "" })}>✕ Показати все</button></p>`;

  // Телефон: перелік або один запис на весь екран. Редактори лишаються змонтованими й лише ховаються —
  // чернетки й аудіо не губляться, коли повертаєтесь до переліку.
  if (narrow.value) {
    const showEditor = phoneOpen && activeItem;
    return html`<div class="archive-page phone">
      <div hidden=${showEditor}>${summaryNode}${selection}${list}${help}</div>
      <div class="phone-editor" hidden=${!showEditor}>
        <div class="phone-editor-bar">
          <button type="button" class="ghost small-button" onClick=${() => { controllers.current.get(activeId)?.audio.current?.pause(); setPhoneOpen(false); }}>← Перелік</button>
          <span class="muted small">${index + 1} з ${items.length}${page.total > items.length ? ` (усього ${page.total})` : ""}</span>
          <span class="seg"><button type="button" aria-label="Попередній запис" onClick=${() => step(-1)}>‹</button><button type="button" aria-label="Наступний запис" onClick=${() => step(1)}>›</button></span>
        </div>
        ${editors}
      </div>
      ${undoBar}
    </div>`;
  }
  return html`<div class="archive-page">
    <div class="archive-main">
      ${summaryNode}
      ${selection}
      ${editors}
      ${help}
    </div>
    ${list}
    ${undoBar}
  </div>`;
}
