// Редактор одного запису архіву: тип, почутий текст із підсвіткою й перевіркою оформлення, ролі, збереження.
// Створюється, коли запис уперше відкрили, і далі живе: чернетка, аудіо й підказки не губляться при переходах.
import { html, memo, useEffect, useMemo, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { navigate } from "../router.js";
import { ArmedButton, note } from "../ui.js";
import { archiveDrafts } from "../badges.js";
import { STATUS } from "../labels.js";
import { fix, pct } from "../format.js";
import { Player, prefs, setPrefs } from "./player.js";
import { approximateWordCues, highlightTokens } from "./wave.js";

export const ROW_KIND = { speech: "Мовлення", room: "Без мовлення", unclear: "Нерозбірливо" };
export const CATEGORY_KEYS = { "1": "speech", "2": "room", "3": "unclear" };
export const STATUS_HELP = {
  ready: "Текст дійшов до обробки: шукаються позивні й команди; подія й Telegram — за режимами користувачів",
  ready_fallback: "Обробка тексту дала збій — далі пішов текст Whisper без виправлень",
  empty_text: "Whisper тексту не дав (часто тиша або зациклення)", low_rms: "Затихо — до Whisper не дійшло",
  blacklist: "Текст збігся з фразою-галюцинацією з чорного списку — відкинуто", garbage: "Довге сміття Whisper — відкинуто",
  short_garbage: "Короткий шум зі списку — відкинуто", bare_callsign: "Лише позивний без змісту — відкинуто",
  dictionary_echo: "Whisper переписав перелік назв із підказки — відкинуто", low_confidence: "Коротка фраза з низькою впевненістю — відкинуто",
};
const speechLike = label => ["speech", "unclear"].includes(label);
const splitRoles = text => (text || "").split(",").map(v => v.trim()).filter(Boolean);
const sameRole = (a, b) => a.toLocaleLowerCase("uk") === b.toLocaleLowerCase("uk");
const words = value => ` ${value.toLocaleLowerCase("uk").replace(/[ʼ'’`]/g, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim()} `;
const roleValues = role => (role.absent ? [] : splitRoles(role.text));
const readRole = (role, multi) => (role.text.trim() ? role.text : multi ? null : "");
// Знімок того, що піде на сервер: від нього рахуємо «не збережено».
const snap = d => JSON.stringify({ reference: d.text, label: d.label, reference_recipient: readRole(d.rec, d.multi),
  reference_sender: readRole(d.snd, d.multi), multiple_messages: d.multi });
export const heardOf = item => (item.data?.final_text || item.data?.raw_text || "").replace(/\s*\.\s*$/, "");
const eventNo = item => /^db:(\d+)$/.exec(item.data?.fix_id || "")?.[1];

// navigator.clipboard є лише на https і localhost; панель Pi — http-адреса Tailscale.
async function copyText(value) {
  if (navigator.clipboard?.writeText) { try { await navigator.clipboard.writeText(value); return; } catch (_) { /* далі — звичайне */ } }
  const area = document.createElement("textarea"), focused = document.activeElement;
  area.value = value; area.readOnly = true; area.style.cssText = "position:fixed;top:0;left:0;opacity:0";
  document.body.append(area); area.select();
  const copied = document.execCommand("copy");
  area.remove(); focused?.focus?.({ preventScroll: true });
  if (!copied) throw new Error("copy");
}
const CopyChip = ({ text, value, what }) => html`<button type="button" class="rec-copy" title=${`${what}: клік — скопіювати`}
  onClick=${e => { e.stopPropagation(); copyText(value).then(() => note(`${what} скопійовано: ${value}`), () => note(`Не скопіювалося. ${what}: ${value}`)); }}>${text}</button>`;

export async function addCallsign(entry) {
  const line = entry.trim();
  if (!line) return;
  const dictionary = (await request("/api/dictionaries")).callsigns;
  if (!dictionary.entries.some(e => e.enabled && e.raw_line.trim().toLocaleLowerCase("uk") === line.toLocaleLowerCase("uk"))) {
    await request("/api/dictionaries/callsigns", "PUT", { entries: [...dictionary.entries, { raw_line: line, enabled: true }], expected_version: dictionary.version });
  }
  note(`Позивний «${line}» додано. Приймач підхопить зміну за кілька секунд.`);
}

// Видалити надіслану фразу в усіх отримувачів (Telegram дозволяє лише протягом 48 год).
export function TelegramRecall({ item, onChange }) {
  const t = item.telegram;
  if (!t || (!t.copies && !t.pending && !t.requested && !t.hidden && !t.exhausted)) return null;
  if (t.pending) return html`<span class="chip">видаляється в Telegram… (${t.pending})</span>`;
  if (!t.exhausted && !t.copies && (t.requested || t.hidden)) return html`<span class="chip">видалено в Telegram</span>`;
  if (!t.copies) return html`<span class="chip">у чатах копій немає</span>`;
  if (!t.deletable) return html`<span class="chip" title="Минуло понад 48 год — Telegram не дозволяє ботові видалити повідомлення">у чатах: ${t.copies}</span>`;
  const hours = Math.max(1, Math.floor((t.deletable_until * 1000 - Date.now()) / 3600000));
  async function recall() {
    const r = await request(`/api/recordings/${item.id}/telegram-delete`, "POST");
    onChange({ ...t, ...r });
    note(r.queued ? `Видаляється в ${r.queued} чатах — бот зробить це за кілька секунд (якщо приймач запущено).` : "Фразу приховано; копій у чатах не лишилося.");
  }
  return html`<${ArmedButton} class="ghost small-button danger-text" question=${`Видалити в ${t.copies} чатах? Не скасувати`} onConfirm=${recall}
    title=${`Видалити в Telegram у всіх: повідомлення зникне в ${t.copies} отримувачів і в журналі. Можна ще ≈${hours} год.`}>
    ${t.exhausted ? `Повторити видалення (${t.exhausted})` : `🗑 у всіх (${t.copies})`}<//>`;
}

// Коди доби запису: змінюються о change_hour (20:00), тож вечірній запис належить наступній добі.
function CodesApron({ codes, created }) {
  if (!codes) return null;
  const at = new Date(created * 1000);
  if (at.getHours() >= (codes.change_hour ?? 20)) at.setDate(at.getDate() + 1);
  const day = `${at.getFullYear()}-${String(at.getMonth() + 1).padStart(2, "0")}-${String(at.getDate()).padStart(2, "0")}`;
  const entry = (codes.items || []).find(e => e.day === day), label = `${day.slice(8, 10)}.${day.slice(5, 7)}`;
  const has = entry?.codes?.length;
  return html`<button type="button" class=${`codes-apron${has ? "" : " missing"}`} onClick=${() => navigate("codes")}
    title=${has ? `Коди доби запису (${entry.period?.join(" — ") || label}); постійні не показано. Клік — сторінка кодів` : "Коди доби запису ще не внесено. Клік — внести"}>
    <span class="codes-label">Коди доби ${label}</span>
    ${has ? entry.codes.map(code => html`<b class="codes-code" key=${code}>${code}</b>`) : html`<span class="codes-missing">не внесено</span>`}
  </button>`;
}

function RoleField({ title, role, onChange }) {
  return html`<div class="recording-role">
    <span class="role-title">${title}</span>
    <input type="text" maxlength="300" value=${role.text} disabled=${role.absent} aria-label=${`${title}: позивний`}
      placeholder=${role.absent ? "не вказано у фразі" : "невідомо"} onInput=${e => onChange({ absent: false, text: e.currentTarget.value })} />
    <button type="button" class=${`ghost role-none${role.absent ? " on" : ""}`} aria-pressed=${role.absent}
      title=${`«${title}» у фразі не вказано (порожнє поле — ще не перевірено)`}
      onClick=${() => onChange(role.absent ? { absent: false, text: role.text } : { absent: true, text: "" })}>∅</button>
  </div>`;
}

function initDraft(item) {
  const label = item.label || "speech";
  let draft = { text: item.reference ?? heardOf(item), label, rec: { absent: item.reference_recipient === "", text: item.reference_recipient || "" },
    snd: { absent: item.reference_sender === "", text: item.reference_sender || "" }, multi: item.multiple_messages === 1 };
  if (!speechLike(label)) draft = { ...draft, text: "", rec: { absent: true, text: "" }, snd: { absent: true, text: "" } };
  const flags = { multiTouched: item.multiple_messages === 0, multiAuto: false,
    rolesAuto: item.reference_recipient == null && item.reference_sender == null, rolesAutoApplied: false };
  return { draft: syncMulti(draft, flags), flags };
}
// «/» (чи старий «|») у тексті — кілька передач: позначка ставиться сама й знімається, лише якщо її поставила підстановка.
function syncMulti(d, flags) {
  if (flags.multiTouched) return d;
  const split = /[|/]/.test(d.text);
  if (split && !d.multi) { flags.multiAuto = true; return { ...d, multi: true }; }
  if (!split && flags.multiAuto) { flags.multiAuto = false; return { ...d, multi: false }; }
  return d;
}

function EditorImpl({ item: initial, active, codes, api }) {
  const start = useMemo(() => initDraft(initial), []);
  const [item, setItem] = useState(initial);
  const [d, setD] = useState(start.draft);
  const [done, setDone] = useState(initial.reference !== null);
  const [suggestions, setSuggestions] = useState([]);
  const [renamed, setRenamed] = useState({});
  const [lint, setLint] = useState(initial.text_check ? { text: start.draft.text, result: initial.text_check } : null);
  const [status, setStatus] = useState({ text: "", tone: "muted" });
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);   // state устаревает між двома швидкими натисканнями
  const audio = useRef(null), input = useRef(null), backdrop = useRef(null);
  const flags = useRef(start.flags), saved = useRef(snap(start.draft));
  const dRef = useRef(d), itemRef = useRef(item), doneRef = useRef(done);
  dRef.current = d; itemRef.current = item; doneRef.current = done;
  const dirty = snap(d) !== saved.current;
  const url = `/api/recordings/${initial.id}/audio`;
  const visible = speechLike(d.label);

  const update = (patch, { touchRoles = false } = {}) => {
    if (touchRoles) { flags.current.rolesAuto = false; flags.current.rolesAutoApplied = false; }
    setD(prev => syncMulti({ ...prev, ...patch }, flags.current));
  };

  // Ролі підставляються самі, доки оператор не змінив їх уручну; уже розмічені не перезаписуються.
  // Підставлене в нерозмічений запис — вихідний стан, а не правка: картка не стає «не збережено».
  function applyAutoRoles(roles) {
    if (!flags.current.rolesAuto) return;
    flags.current.rolesAutoApplied = Boolean(roles);
    setD(prev => {
      const next = { ...prev, rec: { absent: false, text: roles?.recipient || "" }, snd: { absent: false, text: roles?.sender || "" } };
      if (itemRef.current.reference === null && snap(prev) === saved.current) saved.current = snap(next);
      return next;
    });
  }
  // Позивні зі словника в набраному тексті.
  useEffect(() => {
    const timer = setTimeout(async () => {
      if (!speechLike(d.label) || !d.text.trim()) { setSuggestions([]); applyAutoRoles(null); return; }
      try {
        const result = await request("/api/recordings/suggest-roles", "POST", { text: d.text });
        setSuggestions(result.callsigns || []);
        applyAutoRoles(dRef.current.multi ? null : result.roles);
      } catch (_) { setSuggestions([]); }
    }, 350);
    return () => clearTimeout(timer);
  }, [d.text, d.label, d.multi]);

  // Перевірка оформлення: пробіли, цифри групами, «з», апостроф, назви словника. Лише підказки.
  const pending = useRef(new Map());
  function textCheck(text) {
    if (pending.current.has(text)) return pending.current.get(text);
    const p = request("/api/text-check", "POST", { text, at: initial.created, highlights: true });
    pending.current.set(text, p);
    const clear = () => { if (pending.current.get(text) === p) pending.current.delete(text); };
    p.then(clear, clear);
    return p;
  }
  const first = useRef(true);
  useEffect(() => {
    const delay = first.current ? 0 : 500;
    first.current = false;
    const text = d.text;
    const timer = setTimeout(async () => {
      if (!speechLike(d.label) || !text.trim()) { setLint(null); return; }
      try { const result = await textCheck(text); if (dRef.current.text === text) setLint({ text, result }); }
      catch (_) { /* підказки не обов'язкові */ }
    }, delay);
    return () => clearTimeout(timer);
  }, [d.text, d.label]);
  const result = lint && lint.text === d.text ? lint.result : null;
  const issues = result?.issues || [];
  const formatted = issues.length && result.formatted && result.formatted !== d.text ? result.formatted : null;
  const tokens = useMemo(() => highlightTokens(d.text, result?.highlights || []), [d.text, result]);

  // Esc у полі — застосувати правки оформлення; вихід із поля після правки — виправити підозріле написання.
  async function freshCheck() {
    const text = dRef.current.text;
    if (!speechLike(dRef.current.label) || !text.trim()) return null;
    try { const r = await textCheck(text); if (dRef.current.text !== text) return null; setLint({ text, result: r }); return r; } catch (_) { return null; }
  }
  async function applyFormatting() {
    if (spelling.current) await spelling.current;
    const r = await freshCheck();
    if (!r?.issues?.length || !r.formatted || r.formatted === dRef.current.text) return false;
    update({ text: r.formatted });
    return true;
  }
  const spelling = useRef(null), onFocusValue = useRef(null), savePressed = useRef(false);
  function onBlur(event) {
    if (event.relatedTarget?.classList?.contains("save-primary") || savePressed.current) { onFocusValue.current = null; savePressed.current = false; return; }
    if (onFocusValue.current === null || dRef.current.text === onFocusValue.current) return;
    onFocusValue.current = null;
    spelling.current = freshCheck().then(r => {
      const fix = (r?.issues || []).find(i => i.kind === "spelling" && !i.manual_only && i.fixed_text && i.fixed_text !== dRef.current.text);
      if (!fix) return false;
      update({ text: fix.fixed_text }); note("Підозріле написання виправлено автоматично.");
      return true;
    }).catch(() => false).finally(() => { spelling.current = null; });
  }
  // Поле росте разом із текстом.
  useEffect(() => { const el = input.current; if (el && active) { el.style.height = "auto"; el.style.height = `${el.scrollHeight + 2}px`; } }, [d.text, active, visible]);

  // Слово, що звучить: позначка на шарі під полем (орієнтовно, за паузами у звуці).
  const cues = useRef({ text: null, guide: null, list: [], on: [] });
  function onFrame(time, guide) {
    const c = cues.current, box = backdrop.current, a = audio.current;
    if (!box || !a) return;
    if (c.text !== dRef.current.text || c.guide !== guide) { c.text = dRef.current.text; c.guide = guide; c.list = approximateWordCues(c.text, guide); }
    const near = !a.ended && guide?.spans.some(([s, e]) => s <= time && time < e + .2);
    const cue = near ? c.list.findLast(x => x.start <= time) : null;
    const next = cue ? [...box.children].filter(n => Number(n.dataset.from) < cue.to && Number(n.dataset.to) > cue.from) : [];
    for (const n of c.on) if (!next.includes(n)) n.classList.remove("transcript-playing");
    for (const n of next) n.classList.add("transcript-playing");
    c.on = next;
  }

  async function submit(draft = dRef.current, quickUndo = null) {
    if (savingRef.current) return;
    savingRef.current = true; setSaving(true); setStatus({ text: "Зберігаю…", tone: "muted" });
    const before = itemRef.current, wasDone = doneRef.current;
    const previous = { reference: before.reference ?? null, label: before.reference == null ? null : before.label ?? null,
      reference_recipient: before.reference_recipient ?? null, reference_sender: before.reference_sender ?? null,
      multiple_messages: before.multiple_messages == null ? null : Boolean(before.multiple_messages),
      reviewed_at: before.reviewed_at ?? null, reference_source: before.reference_source ?? null };
    try {
      if (spelling.current) { await spelling.current; draft = dRef.current; }
      const sent = snap(draft);
      const r = await request(`/api/recordings/${initial.id}/review`, "PUT", { reference: draft.text, label: draft.label, expected_revision: before.revision,
        reference_recipient: readRole(draft.rec, draft.multi), reference_sender: readRole(draft.snd, draft.multi), multiple_messages: speechLike(draft.label) ? draft.multi : null });
      saved.current = sent;
      const next = { ...before, revision: r.revision, reference: r.reference, label: r.label, quality: r.quality, role_quality: r.role_quality };
      for (const key of ["reviewed_at", "reference_recipient", "reference_sender", "multiple_messages", "reference_source"]) next[key] = r[key];
      setItem(next); setDone(true);
      if (quickUndo) api.offerUndo({ title: ROW_KIND[r.label] || r.label, id: initial.id, run: () => undoQuick(previous, wasDone, quickUndo) });
      const synced = { updated: " · подію й повідомлення в Telegram оновлено", hidden: " · повідомлення видалене — Telegram не змінено", failed: " · подію оновити не вдалося" }[r.event_sync] || "";
      const learnFailed = r.learning_sync?.status === "failed";
      const learned = learnFailed ? " · навчання не синхронізовано, повторіть збереження" : r.learning_sync?.candidates ? ` · словесних пар: ${r.learning_sync.candidates}` : "";
      const recall = r.telegram_recall?.status === "scheduled"
        ? ` · відкликання копій Telegram, якщо вони є, — через ${Math.ceil(r.telegram_recall.after_seconds)} с; швидке скасування мітки зупинить очікування` : "";
      const time = new Date().toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" });
      setStatus({ text: `✓ Збережено о ${time}${synced}${learned}${recall}`, tone: r.event_sync === "failed" || learnFailed ? "alert" : "ok" });
      if (learnFailed) note("Еталон збережено, але навчання не синхронізовано. Повторіть збереження цієї картки.");
      else note(recall ? `Еталон збережено${recall}. Видалені повідомлення не відновлюються.`
        : r.event_sync === "updated" ? "Еталон збережено; подію й повідомлення в Telegram оновлено." : "Еталон збережено.");
      api.saved(initial.id, { wasReviewed: before.reference !== null, advance: !learnFailed && r.event_sync !== "failed" && snap(dRef.current) === sent });
    } catch (error) {
      setStatus({ text: `${error.uncertain ? "Збереження не підтверджено" : "Не збережено"}: ${error.message}`, tone: "alert" }); note(error.message);
    } finally { savingRef.current = false; setSaving(false); }
  }
  // «↶ Скасувати» швидку розмітку: запис у базі — як був; картка — з тим самим текстом і ролями.
  async function undoQuick(previous, wasDone, before) {
    const r = await request(`/api/recordings/${initial.id}/restore`, "POST", { ...previous, expected_revision: itemRef.current.revision });
    const next = { ...itemRef.current };
    for (const key of ["revision", "reference", "label", "reviewed_at", "reference_recipient", "reference_sender", "multiple_messages", "reference_source"]) next[key] = r[key];
    setItem(next); setDone(wasDone);
    saved.current = before.saved; setD(before.draft);
    setStatus({ text: "↶ Розмітку скасовано", tone: "muted" });
    api.restored(initial.id, r.reference === null);
  }
  // Тип запису; «Без мовлення» зберігається одразу (клавіша 2 або клік).
  function setCategory(value, quick) {
    const prev = dRef.current;
    let next = { ...prev, label: value };
    if (!speechLike(value)) next = { ...next, text: "", rec: { absent: true, text: "" }, snd: { absent: true, text: "" } };
    setD(next); dRef.current = next;
    if (quick && !speechLike(value)) submit(next, { draft: prev, saved: saved.current });
  }

  // Стан для рядка переліку й лічильника незбереженого.
  useEffect(() => {
    api.state(initial.id, { dirty, text: d.text, remarks: issues.length > 0, done, label: item.label, reference: item.reference });
  }, [dirty, d.text, issues.length, done, item.label, item.reference]);
  // Керування з клавіатури сторінки.
  api.register(initial.id, { audio, setCategory, submit: () => submit(), applyFormatting, isDone: () => doneRef.current,
    focusText: () => input.current && !input.current.closest("[hidden]") && input.current.focus() });

  // Ролі одним рядком: позивні з фрази (і вже вказані) з перемикачами «Кому / Від».
  const names = [];
  for (const name of [...suggestions.map(n => renamed[n] ?? n), ...roleValues(d.rec), ...roleValues(d.snd)])
    if (!names.some(n => sameRole(n, name))) names.push(name);
  function toggleRole(which, name) {
    const role = d[which], other = which === "rec" ? "snd" : "rec";
    const chosen = roleValues(role).some(v => sameRole(v, name));
    const list = roleValues(role).filter(v => !sameRole(v, name));
    const patch = { [which]: { absent: false, text: (chosen ? list : [...list, name]).join(", ") } };
    if (!chosen && roleValues(d[other]).some(v => sameRole(v, name)))
      patch[other] = { absent: false, text: roleValues(d[other]).filter(v => !sameRole(v, name)).join(", ") };
    update(patch, { touchRoles: true });
  }
  function rename(name, value) {
    value = value.trim();
    if (!value || sameRole(value, name)) return;
    const source = suggestions.find(n => sameRole(renamed[n] ?? n, name));
    if (source) setRenamed(r => ({ ...r, [source]: value }));
    const patch = {};
    for (const which of ["rec", "snd"]) {
      const list = roleValues(d[which]);
      if (list.some(v => sameRole(v, name))) patch[which] = { absent: false, text: list.map(v => (sameRole(v, name) ? value : v)).join(", ") };
    }
    update(patch, { touchRoles: true });
  }

  const it = item, data = it.data || {}, signal = data.signal || {}, at = new Date(it.created * 1000), no = eventNo(it);
  const quality = it.quality;
  const qualityText = !quality ? "Ще не перевірено" : it.label !== "speech" ? "Позначку збережено; до загального WER мовлення не входить."
    : `WER до / після: ${pct(quality.raw_text.wer)} / ${pct(quality.final_text.wer)} · CER до / після: ${pct(quality.raw_text.cer)} / ${pct(quality.final_text.cer)}`;
  const role = key => (data[key] === undefined ? "немає збереженої оцінки" : data[key] || "не визначено");
  const drafts = archiveDrafts.value;
  return html`<article class=${`rec-editor${done ? " done" : ""}${dirty ? " dirty" : ""}${issues.length ? " has-remarks" : ""}`} hidden=${!active}>
    <header class="rec-head">
      <span class="rec-time">${at.toLocaleTimeString("uk-UA")}</span><span class="rec-date">${at.toLocaleDateString("uk-UA")}</span>
      <span class="chip" title=${STATUS_HELP[it.status] || "Що програма зробила із записом"}>${STATUS[it.status] || (it.status === "vad_short" ? "Закоротко (VAD)" : it.status)}</span>
      <${CopyChip} text=${it.id.slice(0, 8)} value=${it.id} what="ID запису" />
      ${no && html`<${CopyChip} text=${`№${no}`} value=${no} what="Номер події" />`}
      ${api.doubtful(it) && html`<span class="chip warn" title="Whisper найменш упевнений (нижня чверть) — уважно прослухайте">сумнівно</span>`}
      ${(signal.clipping_ratio || 0) >= 0.001 && html`<span class="chip bad" title=${`Частка звуку в стелі АЦП; пік ${fix(signal.peak, 2)}. Тихіше рацію чи далі мікрофон`}>перегруз ${pct(signal.clipping_ratio)}</span>`}
      <span class="rec-head-side"><${TelegramRecall} item=${it} onChange=${t => setItem(x => ({ ...x, telegram: t }))} /></span>
    </header>
    <div class="rec-deck">
      <audio ref=${audio} preload="none" src=${url}></audio>
      <${Player} audio=${audio} url=${url} load=${active} onFrame=${onFrame}>
        <button type="button" class=${`deck-drafts${drafts ? " pending" : ""}`} disabled=${!drafts} onClick=${() => api.jumpDraft()}
          title=${drafts ? `Незбережених карток: ${drafts}. Клік — до першої з них` : "Незбережених змін немає"}>${drafts ? `● не збережено: ${drafts} →` : "✓ усе збережено"}</button>
      <//>
    </div>
    <form class="rec-form" onSubmit=${e => { e.preventDefault(); submit(); }}>
      <div class="rec-type">
        <span class="seg type-seg" role="group" aria-label="Тип запису">
          ${Object.entries(CATEGORY_KEYS).map(([key, value]) => html`<button type="button" key=${key} class=${d.label === value ? "on" : ""}
            title=${`Клавіша ${key}`} onClick=${() => setCategory(value, true)}><kbd>${key}</kbd>${ROW_KIND[value]}</button>`)}
        </span>
        ${visible && (d.multi ? html`<span class="multi-badge" title="У тексті є «/»: ролі для такого запису не позначаються">Кілька передач у записі</span>`
          : names.length > 0 && html`<div class="roles-table" title=${flags.current.rolesAutoApplied ? "Ролі підставлено: позивний після «я» — «Від», перед ним — «Кому». Змініть, якщо не так." : ""}>
            ${names.map(name => {
              const missing = !words(d.text).includes(words(name));
              return html`<div class="role-line" key=${name}>
                <input type="text" class=${`role-name${missing ? " missing" : ""}`} value=${name} maxlength="80" aria-label="Позивний"
                  title=${missing ? `«${name}» немає в тексті — перевірте написання` : "Позивний (можна виправити)"}
                  onChange=${e => rename(name, e.currentTarget.value)} onKeyDown=${e => { if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); } }} />
                <span class="seg role-switch" role="radiogroup" aria-label=${`Роль: ${name}`}>
                  ${[["rec", "Кому"], ["snd", "Від"]].map(([which, title]) => {
                    const on = roleValues(d[which]).some(v => sameRole(v, name));
                    return html`<button type="button" key=${which} role="radio" aria-checked=${on} class=${on ? "on" : ""} onClick=${() => toggleRole(which, name)}>${title}</button>`;
                  })}
                </span>
              </div>`;
            })}
          </div>`)}
      </div>
      ${visible && html`<div class="rec-text">
        <div class="text-head"><span class="muted small">Почутий текст</span><${CodesApron} codes=${codes} created=${it.created} /></div>
        <div class="text-input-box">
          <div class="text-input-layer">
            <div class="transcript-backdrop" ref=${backdrop} aria-hidden="true">${tokens.map(t => html`<span key=${`${t.from}`} data-from=${t.from} data-to=${t.to}
              class=${t.kinds.map(k => `transcript-${k}`).join(" ")}>${t.text}</span>`)}${d.text.endsWith("\n") ? " " : ""}</div>
            <textarea ref=${input} rows="2" maxlength="2000" placeholder="Введіть те, що справді чутно…" aria-label="Еталонна розшифровка"
              value=${d.text} onInput=${e => update({ text: e.currentTarget.value })} onFocus=${() => { onFocusValue.current = dRef.current.text; }} onBlur=${onBlur}></textarea>
          </div>
          <button type="button" class=${`fix-all${formatted ? "" : " idle"}`} disabled=${!formatted} onClick=${() => update({ text: formatted })}
            title=${formatted ? "Застосувати всі правки оформлення (пробіли, коми, цифри групами, апостроф)" : "Правок оформлення немає"}>${formatted ? "Виправити оформлення" : "Оформлення ✓"}</button>
        </div>
        <small class="muted highlight-legend">Позивні · команди · межа · хвиля — перевірити; ≈ слово, що звучить, орієнтовне.</small>
      </div>`}
      ${visible && issues.length > 0 && html`<div class="text-check">${[...new Map(issues.map(i => [JSON.stringify([i.kind, i.message, i.dictionary_entry, i.fixed_text]), i])).values()].map(issue => html`
        <div class=${`text-check-item ${issue.kind}`} key=${issue.message}>
          <span class="hint-kind">${issue.dictionary_entry ? "Словник" : { format: "Оформлення", spelling: "Написання", info: "Перевірити" }[issue.kind] || "Підказка"}</span>
          <span class="hint-message">${issue.message}</span>
          ${issue.fixed_text && html`<button type="button" class="ghost small-button" onClick=${() => update({ text: issue.fixed_text })}>Виправити</button>`}
          ${issue.dictionary_entry && html`<button type="button" class="ghost small-button" title=${`Додати рядок «${issue.dictionary_entry}» у словник позивних (перевірте на слух)`}
            onClick=${() => addCallsign(issue.dictionary_entry).then(() => { pending.current.clear(); setLint(null); update({ text: dRef.current.text + "" }); }, e => note(e.message))}>＋ У словник: ${issue.dictionary_entry.replace(":", "")}</button>`}
        </div>`)}</div>`}
      ${visible && html`<div class="recording-roles">
        <${RoleField} title="Кому" role=${d.rec} onChange=${v => update({ rec: v }, { touchRoles: true })} />
        <${RoleField} title="Від" role=${d.snd} onChange=${v => update({ snd: v }, { touchRoles: true })} />
      </div>`}
      <div class="rec-actions">
        <span class=${`${status.tone} small save-status`} role="status">${status.text}</span>
        ${dirty && html`<span class="dirty-badge">Незбережені зміни</span>`}
        <button type="button" class=${`ghost autoplay-toggle${prefs.value.autoplay ? " on" : ""}`} aria-pressed=${prefs.value.autoplay}
          title="Після збереження одразу грати наступний запис" onClick=${() => setPrefs({ autoplay: !prefs.value.autoplay })}>⏭ Далі одразу</button>
        <button type="submit" class="save-primary" disabled=${saving} onPointerDown=${() => { savePressed.current = true; }}>
          ${it.reference === null ? "Зберегти еталон" : "Оновити еталон"}
          ${no && html`<small>→ подія №${no} і Telegram</small>`}
        </button>
      </div>
    </form>
    ${(it.corrections || []).map(c => html`<p class="recording-edit small" key=${c.ts}>${c.changed
      ? `✎ Правка в Mini App: ${c.name} · ${new Date(c.ts * 1000).toLocaleString("uk-UA")}: «${c.from}» → «${c.to}»`
      : `✎ Відкрито й збережено без змін: ${c.name} · ${new Date(c.ts * 1000).toLocaleString("uk-UA")}`}</p>`)}
    ${!it.corrections && it.reference_source === "miniapp" && html`<p class="recording-edit small muted">✎ Еталон із правки в Mini App (автор невідомий: до журналу дій)</p>`}
    ${it.shadow && html`<div class="recording-comparison">
      <p class="recording-raw"><strong>Mac</strong> ${data.final_text || "Текст відсутній"}</p>
      <p class="recording-raw"><strong>Pi · tiny</strong> ${it.shadow.text || "Текст відсутній"}
        ${it.shadow.text?.trim() && html`<button type="button" class="ghost small-button" aria-label="Підставити текст із Pi"
          onClick=${() => { update({ label: "speech", text: it.shadow.text }); setTimeout(() => input.current?.focus()); }}>Підставити</button>`}</p>
    </div>`}
    <div class="rec-apron">
      <div class="apron-raw">
        <p class="recording-raw">Whisper: ${data.raw_text || "Текст відсутній / розпізнавання не виконувалось"}</p>
        ${heardOf(it) && html`<button type="button" class="ghost small-button" title="Підставити в поле текст, який дала програма (замість написаного)"
          onClick=${() => update({ label: speechLike(d.label) ? d.label : "speech", text: heardOf(it) })}>↺ Повернути розпізнане</button>`}
      </div>
      <details class="recording-details"><summary>Технічні деталі</summary>
        <p class="muted small">Тривалість: ${fix(signal.duration_s)} с · рівень: ${fix(signal.rms_dbfs, 1)} dBFS · кліпінг: ${pct(signal.clipping_ratio)} · Whisper: ${fix(data.whisper_s)} с · Qwen: ${fix(data.qwen_s)} с · черга: ${fix(data.queue_wait_s)} с</p>
        ${data.before_llm && data.before_llm !== data.raw_text && html`<p>До Qwen: ${data.before_llm}</p>`}
        ${data.llm_text !== undefined && html`<p>Пропозиція Qwen (${data.llm_accepted ? "прийнято" : "відхилено"}): ${data.llm_text}</p>`}
        <p>Вихід конвеєра: ${data.final_text || "Не передано далі"}</p>
        <p class="muted small">Розбір програми — кому: ${role("predicted_recipient")} · від кого: ${role("predicted_sender")}</p>
        <p class="muted small">${qualityText}</p>
        ${it.shadow?.raw_text && it.shadow.raw_text !== it.shadow.text && html`<p class="recording-raw"><strong>Сирий текст tiny</strong> ${it.shadow.raw_text}</p>`}
        <pre>${JSON.stringify(data, null, 2)}</pre>
      </details>
    </div>
  </article>`;
}

export const Editor = memo(EditorImpl);
