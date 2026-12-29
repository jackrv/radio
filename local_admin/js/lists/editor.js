// Редактор рядків словника чи текстового списку: рядок керування (вибір списку, пошук, «＋ Додати», «Зберегти»),
// ліворуч рядки з перемикачем, праворуч перевірка чернетки й інструменти сторінки.
// Чернетку тримає сторінка (rows/setRows) — перемикання списків і вкладок її не губить.
import { html, memo, useCallback, useEffect, useLayoutEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { note } from "../ui.js";
import { fold, insertSlot, pillParts, rowChanged, rowsDirty, rowsToEntries } from "./lines.js";

let fresh = -1;   // ключі нових рядків (від’ємні — не перетинаються з buildRows)

function badge(row, spotNote) {
  if (!rowChanged(row)) return row.spotlight ? [spotNote, "saved"] : null;
  if (row.savedRaw === null) return ["Чернетка", ""];
  return row.enabled && !row.savedEnabled && row.raw.trim() === row.savedRaw ? ["Тимчасово увімкнено", "temporary"] : ["Чернетка", ""];
}

const Pill = ({ slot }) => html`<span class=${`lr-pill ${slot[2]}`}>${slot[1]}</span>`;

const LineRow = memo(function LineRow({ row, number, targeted, spotNote, slots, onEdit, onToggle, onRemove }) {
  const mark = badge(row, spotNote), changed = rowChanged(row);
  const cls = `lr-row${changed ? " is-draft" : mark ? " is-recent" : ""}${targeted ? " is-targeted" : ""}${row.enabled ? "" : " off"}`;
  const name = number ? `рядок ${number}` : "новий порожній рядок";
  return html`<div class=${cls} data-key=${row.key}>
    <span class="lr-num" title=${number ? `Рядок ${number}` : "Новий порожній рядок"}>${number || "—"}</span>
    <label class="lr-switch" title=${row.enabled ? "Увімкнено — вимкнути" : "Вимкнено — увімкнути"}>
      <input type="checkbox" checked=${row.enabled} aria-label=${`Стан: ${name}`} onChange=${e => onToggle(row.key, e.currentTarget.checked)} /><i></i></label>
    ${(() => {
      const field = html`<input class="lr-line" type="text" value=${row.raw} spellcheck=${false} title=${row.raw} aria-label=${`Текст: ${name}`}
        onInput=${e => onEdit(row.key, e.currentTarget.value)} />`;
      if (!slots) return field;
      // Поза фокусом місця видно пілюлями поверх поля; клік — звичайне редагування тексту.
      return html`<span class="lr-field">${field}<span class="lr-pills" aria-hidden="true">${pillParts(row.raw, slots)
        .map(p => (p.slot ? html`<${Pill} slot=${p.slot} />` : p.word ? html`<span class="lr-pill word">${p.word}</span>` : html`<span>${p.text}</span>`))}</span></span>`;
    })()}
    ${mark && html`<span class=${`lr-badge ${mark[1]}`}>${mark[0]}</span>`}
    <button type="button" class="ghost lr-remove" aria-label=${`Видалити ${name}`} title="Видалити рядок" onClick=${() => onRemove(row.key)}>×</button>
  </div>`;
});

// Повідомлення «Рядок N: …» — з переходом до справжнього поля.
export function Issue({ text, tone = "", onRow }) {
  const m = /^Рядок (\d+):\s*(.*)$/s.exec(text);
  if (!m || !onRow) return html`<li class=${tone}>${text}</li>`;
  return html`<li class=${tone}><button type="button" class="link-button lr-jump" onClick=${() => onRow(Number(m[1]))}>Рядок ${m[1]} ↗</button>: ${m[2]}</li>`;
}
export const splitIssues = message => String(message).split(/;\s*(?=Рядок \d+:)/);

export function ListEditor({ lead, rows, setRows, baseline, addEnabled = true, addFirst = false, slots = null, checkPath, initialWarnings = [], onSave, saveLabel = "Зберегти",
  saveError, undo, reveal, query: initialQuery = "", spotNote = "Вже збережено", children }) {
  const [query, setQuery] = useState(initialQuery);
  const [showOff, setShowOff] = useState(Boolean(initialQuery));
  const [check, setCheck] = useState(null);   // { errors, warnings, entries }
  const [target, setTarget] = useState(null);
  const [saving, setSaving] = useState(false);
  const listRef = useRef(null), focusRef = useRef(null), rowsRef = useRef(rows);
  rowsRef.current = rows;
  // Лише коли пропозиція змінила пошук: на старті він уже такий, а пізній ефект стирав щойно введене.
  const queryRef = useRef(initialQuery);
  useEffect(() => {
    if (queryRef.current === initialQuery) return;
    queryRef.current = initialQuery;
    setQuery(initialQuery); if (initialQuery) setShowOff(true);
  }, [initialQuery]);

  const dirty = rowsDirty(rows, baseline), blank = rows.some(r => !r.raw.trim());
  const entries = rowsToEntries(rows);
  // Перевірка чернетки — ті самі правила, що й у «Зберегти», без запису.
  const entriesKey = JSON.stringify(entries);
  const firstCheck = useRef(true);
  useEffect(() => {
    if (firstCheck.current && !dirty) { firstCheck.current = false; return undefined; }
    firstCheck.current = false;
    setCheck(null);
    const sent = JSON.parse(entriesKey);
    const timer = setTimeout(() => request(checkPath, "PUT", { entries: sent })
      .then(r => setCheck({ errors: r.errors || [], warnings: r.warnings || [], entries: sent })).catch(() => {}), 600);
    return () => clearTimeout(timer);
  }, [entriesKey, checkPath]);

  const onEdit = useCallback((key, raw) => setRows(rs => rs.map(r => (r.key === key ? { ...r, raw } : r))), [setRows]);
  const onToggle = useCallback((key, on) => { if (!on) setShowOff(true); setRows(rs => rs.map(r => (r.key === key ? { ...r, enabled: on } : r))); }, [setRows]);
  const onRemove = useCallback(key => setRows(rs => rs.filter(r => r.key !== key)), [setRows]);

  // Фокус і виділення в полі рядка; рядок — у середину переліку, вікно не смикається.
  useLayoutEffect(() => {
    const want = focusRef.current;
    if (!want) return;
    const field = listRef.current?.querySelector(`[data-key="${want.key}"] .lr-line`);
    if (!field) return;
    focusRef.current = null;
    field.focus({ preventScroll: true });
    const sel = want.selection || { start: 0, end: field.value.length };
    field.setSelectionRange?.(sel.start, sel.end);
    const list = listRef.current, row = field.closest(".lr-row");
    list.scrollTop += row.getBoundingClientRect().top + row.offsetHeight / 2 - list.getBoundingClientRect().top - list.clientHeight / 2;
  });
  const focusKey = (key, selection) => {
    const row = rowsRef.current.find(r => r.key === key);
    if (row && !row.enabled) setShowOff(true);
    focusRef.current = { key, selection };
    setTarget(key);
  };
  // Перехід до вставленого (пропозиція, кандидат): спершу змінений рядок, інакше підсвічений.
  useEffect(() => {
    if (!reveal) return;
    const pick = rowsRef.current.find(r => r.spotlight && rowChanged(r)) || rowsRef.current.find(r => r.spotlight);
    if (pick) { setQuery(""); focusKey(pick.key, reveal.selections?.get(pick.raw.trim())); }
  }, [reveal]);
  // «Рядок N» з перевірки: номер рахується серед непорожніх рядків, як на сервері.
  const toRow = (number, sent) => {
    const filled = rowsRef.current.filter(r => r.raw.trim()), row = filled[number - 1];
    if (!row || (sent && row.raw.trim() !== sent[number - 1]?.raw_line)) { note("Рядок уже змінено. Перевірте поточну чернетку ще раз."); return; }
    setQuery(""); focusKey(row.key);
  };

  function add() {
    const row = { key: fresh--, raw: query.trim(), enabled: addEnabled, savedRaw: null, savedEnabled: false, spotlight: false };
    setRows(rs => (addFirst ? [row, ...rs] : [...rs, row]));
    setQuery("");
    focusKey(row.key);
  }
  // Пілюля з панелі — у рядок із курсором (фокус не губиться: onMouseDown), інакше — новий рядок.
  function insert(token) {
    const el = document.activeElement, row = el?.classList?.contains("lr-line") && listRef.current?.contains(el) ? el.closest(".lr-row") : null;
    if (row) {
      const key = Number(row.dataset.key), r = insertSlot(el.value, el.selectionStart ?? el.value.length, el.selectionEnd ?? el.value.length, token);
      setRows(rs => rs.map(x => (x.key === key ? { ...x, raw: r.raw } : x)));
      focusKey(key, { start: r.caret, end: r.caret });
      return;
    }
    const fresh_ = { key: fresh--, raw: `${token} `, enabled: addEnabled, savedRaw: null, savedEnabled: false, spotlight: false };
    setRows(rs => (addFirst ? [fresh_, ...rs] : [...rs, fresh_]));
    focusKey(fresh_.key, { start: token.length + 1, end: token.length + 1 });
  }
  async function save() {
    setSaving(true);
    try { await onSave(entries); } finally { setSaving(false); }
  }

  const q = fold(query);
  let n = 0;
  const numbers = new Map(rows.map(r => [r.key, r.raw.trim() ? ++n : 0]));
  const visible = rows.filter(r => !q || fold(r.raw).includes(q));
  const on = visible.filter(r => r.enabled), off = visible.filter(r => !r.enabled), offTotal = rows.filter(r => !r.enabled).length;
  const line = r => html`<${LineRow} key=${r.key} row=${r} number=${numbers.get(r.key)} targeted=${r.key === target} spotNote=${spotNote}
    slots=${slots} onEdit=${onEdit} onToggle=${onToggle} onRemove=${onRemove} />`;
  const status = saving ? ["Зберігаю…", "muted"] : saveError ? null : blank ? ["Заповніть або видаліть порожній рядок", "warn-text"]
    : dirty ? ["Є незбережені зміни", "warn-text"] : null;
  const issues = check ? [...check.errors.map(t => [t, "bad"]), ...check.warnings.map(t => [t, "warn"])] : initialWarnings.map(t => [t, "warn"]);

  return html`<div class="list-page">
    <div class="list-bar">
      ${lead}
      <div class="list-tools">
        <input type="search" class="list-search" placeholder="Знайти рядок" aria-label="Знайти рядок" value=${query}
          onInput=${e => setQuery(e.currentTarget.value)} onKeyDown=${e => { if (e.key === "Enter" && e.metaKey) add(); }} />
        <button type="button" class="ghost" onClick=${add} title="Новий рядок отримає текст із пошуку">＋ Додати</button>
        ${undo && html`<button type="button" class="ghost small-button" onClick=${undo.run}>${undo.label}</button>`}
        ${status && html`<span class=${`small list-status ${status[1]}`} role="status">${status[0]}</span>`}
        <button type="button" class=${`list-save${dirty ? " needs-save" : ""}`} disabled=${!dirty || blank || saving} onClick=${save}>${saveLabel}</button>
      </div>
      ${Array.isArray(slots) && html`<div class="lr-palette" aria-label="Вставити місце шаблону">
        ${slots.map(s => html`<button type="button" class=${`lr-pill ${s[2]}`} title=${`${s[3]} · вставити ${s[0]}`}
          onMouseDown=${e => e.preventDefault()} onClick=${() => insert(s[0])}>${s[1]}</button>`)}</div>`}
      ${saveError && html`<ul class="list-issues save-error" role="alert">${splitIssues(saveError).map(t => html`<${Issue} text=${t} tone="bad" onRow=${nr => toRow(nr)} />`)}</ul>`}
    </div>
    <div class="list-body">
      <div class="lr-list" ref=${listRef}>
        ${!rows.length ? html`<p class="muted small">Список порожній. Додайте рядок.</p>`
          : q && !visible.length ? html`<p class="muted small">За запитом рядків не знайдено.</p>` : on.map(line)}
        ${offTotal > 0 && html`<details class="lr-off" open=${showOff || Boolean(q && off.length)} onToggle=${e => setShowOff(e.currentTarget.open)}>
          <summary>Вимкнені (${offTotal})</summary>${off.map(line)}</details>`}
      </div>
      <aside class="list-aside">
        <section class="list-check" aria-label="Перевірка чернетки">
          ${issues.length ? html`<ul class="list-issues">${issues.map(([t, tone]) => html`<${Issue} text=${t} tone=${tone} onRow=${nr => toRow(nr, check?.entries)} />`)}</ul>`
            : check ? html`<p class="ok-text small">✓ Помилок у рядках немає</p>`
            : dirty ? html`<p class="muted small">Перевіряю чернетку…</p>` : html`<p class="muted small">Чернетка перевіряється під час правки.</p>`}
        </section>
        ${children}
      </aside>
    </div>
  </div>`;
}

// Вибір списку: кнопки з кількістю ввімкнених рядків (лише тут, без дублів); крапка — є чернетка.
export function ListPicker({ items, value, onPick }) {
  return html`<div class="list-picker" role="tablist">${items.map(([id, title, count, draft]) => html`<button type="button" key=${id} role="tab"
    aria-selected=${id === value} class=${`nav-chip${id === value ? " on" : ""}`} onClick=${() => onPick(id)}>
    ${title}${typeof count === "number" ? html` <b>${count}</b>` : ""}${draft ? html`<i class="draft-dot" title="Є незбережена чернетка"></i>` : ""}</button>`)}</div>`;
}
