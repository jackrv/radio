// Рядки словників і текстових списків: розбір, вставка пропозицій із позначкою, зіставлення чернетки зі збереженим.
// Чисті функції без DOM (перевіряються tests/test_panel_lists.cjs); логіка — як у старій панелі.

export const fold = value => String(value ?? "").trim().toLocaleLowerCase("uk");

export function toLines(entries) { return entries.map(e => (e.enabled ? "" : "# ") + e.raw_line).join("\n"); }
export function fromLines(text) {
  const entries = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    if (line.startsWith("#")) { const rest = line.replace(/^#+/, "").trim(); if (rest) entries.push({ raw_line: rest, enabled: false }); }
    else entries.push({ raw_line: line, enabled: true });
  }
  return entries;
}

function collect(rows, marked) {
  let offset = 0;
  const highlights = [];
  rows.forEach((row, index) => {
    for (const range of marked.get(index) || []) highlights.push({ start: offset + range.start, end: offset + range.end });
    offset += row.length + 1;
  });
  return highlights;
}

// Уже збережені рядки (додані кнопкою «Додати» з кандидатів) — лише позначити.
export function highlightExistingListLines(text, insert) {
  const rows = text ? text.split("\n") : [];
  const remaining = new Map();
  for (const item of insert.lines) remaining.set(fold(item.line), (remaining.get(fold(item.line)) || 0) + 1);
  const highlights = [];
  let offset = 0;
  rows.forEach(row => {
    const key = fold(row), count = remaining.get(key) || 0;
    if (count) {
      highlights.push({ start: offset, end: offset + row.length });
      if (count === 1) remaining.delete(key); else remaining.set(key, count - 1);
    }
    offset += row.length + 1;
  });
  return highlights;
}

// Аліас позивного дописується до рядка свого позивного; решта — окремим рядком. Повтори пропускаються.
export function insertListLines(text, insert) {
  const rows = text ? text.split("\n") : [];
  const marked = new Map();
  const mark = (row, start, end) => marked.set(row, [...(marked.get(row) || []), { start, end }]);
  let added = 0;
  for (const item of insert.lines) {
    if (insert.list === "callsign_aliases") {
      const at = rows.findIndex(r => r.includes(":") && fold(r.split(":")[0].replace(/^#\s*/, "")) === fold(item.callsign) && !r.trim().startsWith("#"));
      if (at < 0) {
        const row = rows.length;
        rows.push(`${item.callsign}: ${item.line}`); added++;
        mark(row, 0, rows[row].length);
        continue;
      }
      const variants = rows[at].split(":").slice(1).join(":").split(",").map(fold);
      if (variants.includes(fold(item.line))) continue;
      const previous = rows[at].replace(/[\s,]+$/, "");
      rows[at] = `${previous}, ${item.line}`; added++;
      mark(at, previous.length + 2, rows[at].length);
    } else if (!rows.some(r => fold(r) === fold(item.line))) {
      const row = rows.length;
      rows.push(item.line); added++;
      mark(row, 0, item.line.length);
    }
  }
  return { text: rows.join("\n"), added, highlights: collect(rows, marked) };
}

const allows = (numbers, number) => numbers.some(value => {
  if (fold(value) === fold(number)) return true;
  const range = value.match(/^(\d+)-(\d+)$/);
  return range && Number(number) >= Number(range[1]) && Number(number) <= Number(range[2]);
});

// Номер позивного дописується до його рядка (вимкнений рядок вмикається); новий позивний — новим рядком.
export function insertDictionaryLines(text, insert) {
  const rows = text ? text.split("\n") : [];
  const marked = new Map();
  const mark = (row, start, end) => marked.set(row, [...(marked.get(row) || []), { start, end }]);
  let added = 0;
  for (const item of insert.lines) {
    const at = rows.findIndex(row => fold(row.trim().replace(/^#\s*/, "").split(":", 1)[0]) === fold(item.callsign));
    if (at < 0) {
      const row = rows.length;
      rows.push(`${item.callsign}: ${item.number}`); added++;
      mark(row, 0, rows[row].length);
      continue;
    }
    const active = rows[at].trim().replace(/^#\s*/, "");
    const [name, ...tail] = active.split(":");
    const numbers = tail.join(":").trim().split(/[,\s]+/).filter(Boolean);
    const alreadyAllowed = allows(numbers, item.number);
    const wasDisabled = rows[at].trim().startsWith("#");
    if (alreadyAllowed && !wasDisabled) continue;
    if (!alreadyAllowed) numbers.push(item.number);
    rows[at] = `${name.trim()}: ${numbers.join(" ")}`; added++;
    if (alreadyAllowed) mark(at, 0, rows[at].length);
    else mark(at, rows[at].length - item.number.length, rows[at].length);
  }
  return { text: rows.join("\n"), added, highlights: collect(rows, marked) };
}

// Які рядки підсвітити й що в них виділити після вставки.
export function draftOptions(text, highlights, insert = null) {
  const selections = new Map();
  const spotlight = highlights.map(range => {
    const start = text.lastIndexOf("\n", range.start - 1) + 1;
    const next = text.indexOf("\n", range.start);
    const full = text.slice(start, next < 0 ? text.length : next);
    const line = fromLines(full)[0]?.raw_line;
    if (line && !selections.has(line)) {
      const offset = start + full.indexOf(line);
      selections.set(line, { start: Math.max(0, range.start - offset), end: Math.min(line.length, range.end - offset) });
    }
    return line;
  }).filter(Boolean);
  if (insert) {
    const lines = new Set(insert.lines.map(item => fold(item.line || "")));
    for (const entry of fromLines(text)) {
      const [name, ...tail] = entry.raw_line.split(":");
      const named = insert.lines.some(item => fold(name) === fold(item.callsign || "") && (
        insert.list === "callsign_aliases" ? tail.join(":").split(",").some(value => fold(value) === fold(item.line || ""))
          : insert.list === "callsigns" && allows(tail.join(":").split(/[,\s]+/).filter(Boolean), item.number)));
      if (named || (!["callsigns", "callsign_aliases"].includes(insert.list) && lines.has(fold(entry.raw_line)))) spotlight.push(entry.raw_line);
      if (named && !selections.has(entry.raw_line)) {
        const item = insert.lines.find(i => fold(name) === fold(i.callsign || ""));
        const needle = insert.list === "callsign_aliases" ? item?.line : item?.number;
        const at = needle ? fold(entry.raw_line).indexOf(fold(needle), name.length + 1) : -1;
        if (at >= 0) selections.set(entry.raw_line, { start: at, end: at + needle.length });
      }
    }
  }
  return { spotlight: [...new Set(spotlight)], selections };
}

// Чернетка без правила зі звіту впливу: аліас прибирається з рядка й лишається вимкненим окремо.
export function withoutImpactRule(entries, type, label) {
  const norm = value => fold(value).replace(/[’'`]/g, "ʼ").replace(/\s+/g, " ");
  const [heard, target] = label.split(" → "), next = [];
  let matched = false;
  for (const entry of entries) {
    if (!entry.enabled) { next.push(entry); continue; }
    if (["aliases", "callsign_aliases"].includes(type)) {
      const colon = entry.raw_line.indexOf(":"), name = entry.raw_line.slice(0, colon).trim();
      const variants = entry.raw_line.slice(colon + 1).split(",").map(v => v.trim());
      if (colon >= 0 && norm(name) === norm(target) && variants.some(v => norm(v) === norm(heard))) {
        matched = true;
        const remaining = variants.filter(v => norm(v) !== norm(heard));
        if (remaining.length) next.push({ ...entry, raw_line: `${name}: ${remaining.join(", ")}` });
        next.push({ raw_line: `${name}: ${heard}`, enabled: false });
        continue;
      }
    } else if (norm(entry.raw_line).replace(/[.,;!?]+$/, "") === norm(label).replace(/[.,;!?]+$/, "")) {
      matched = true; next.push({ ...entry, enabled: false }); continue;
    }
    next.push(entry);
  }
  if (!matched) throw new Error("Правило вже змінено або відсутнє в списку. Оновіть звіт впливу перед вимкненням.");
  return next;
}

// Рядки чернетки з прив’язкою до збереженого: що нове, що змінене, що тимчасово ввімкнене.
let nextKey = 1;
export function buildRows(entries, baseline, { enable = [], spotlight = [] } = {}) {
  const requested = new Set(enable.map(line => line.trim())), lit = new Set(spotlight.map(line => line.trim()));
  const unused = new Set(baseline.map((_, i) => i));
  const exact = new Map(), names = new Map();
  const rowName = line => (line.includes(":") ? fold(line.split(":")[0]) : null);
  baseline.forEach((entry, i) => {
    const line = entry.raw_line.trim(), name = rowName(line);
    if (!exact.has(line)) exact.set(line, []); exact.get(line).push(i);
    if (name !== null) { if (!names.has(name)) names.set(name, []); names.get(name).push(i); }
  });
  const take = (map, key) => {
    const list = map.get(key);
    while (list?.length && !unused.has(list[0])) list.shift();
    if (!list?.length) return null;
    const i = list.shift(); unused.delete(i); return baseline[i];
  };
  const saved = entries.map(entry => take(exact, entry.raw_line.trim()));
  return entries.map((entry, i) => {
    let s = saved[i];
    if (!s) {
      const name = rowName(entry.raw_line);
      if (name !== null) s = take(names, name);
      else if (unused.has(i)) { s = baseline[i]; unused.delete(i); }
    }
    return { key: nextKey++, raw: entry.raw_line, enabled: Boolean(entry.enabled) || requested.has(entry.raw_line.trim()),
      savedRaw: s ? s.raw_line.trim() : null, savedEnabled: Boolean(s?.enabled), spotlight: lit.has(entry.raw_line.trim()) };
  });
}
export const rowChanged = row => row.savedRaw === null || row.raw.trim() !== row.savedRaw || row.enabled !== row.savedEnabled;
export const rowsToEntries = rows => rows.map(r => ({ raw_line: r.raw.trim(), enabled: r.enabled })).filter(r => r.raw_line);
export function rowsDirty(rows, baseline) {
  const entries = rowsToEntries(rows);
  return rows.some(r => !r.raw.trim()) || entries.length !== baseline.length
    || entries.some((e, i) => e.raw_line !== baseline[i].raw_line.trim() || e.enabled !== Boolean(baseline[i].enabled));
}

// Номери позивного по зростанню: «*» першим, діапазон — за початком, повтори прибрано.
export function sortedNumbers(tokens) {
  const key = n => n === "*" ? -1 : parseInt(n, 10);
  return [...new Set(tokens.filter(Boolean))].sort((a, b) => key(a) - key(b) || a.localeCompare(b));
}

// «назва: номер» з редактора: номер дописується в наявний увімкнений рядок цієї назви
// (номери по порядку), інакше — новий рядок у кінці.
export function withCallsign(entries, entry) {
  const line = entry.trim(), colon = line.indexOf(":");
  const name = fold(colon < 0 ? line : line.slice(0, colon)), number = colon < 0 ? "" : line.slice(colon + 1).trim();
  const index = number ? entries.findIndex(e => e.enabled && !e.raw_line.includes("#") && e.raw_line.includes(":")
    && fold(e.raw_line.split(":")[0]) === name) : -1;
  if (index < 0) {
    return entries.some(e => e.enabled && fold(e.raw_line) === fold(line)) ? entries : [...entries, { raw_line: line, enabled: true }];
  }
  const raw = entries[index].raw_line, at = raw.indexOf(":");
  const numbers = raw.slice(at + 1).trim().split(/[\s,;]+/);
  if (numbers.includes(number)) return entries;
  const merged = `${raw.slice(0, at).trim()}: ${sortedNumbers([...numbers, number]).join(" ")}`;
  return entries.map((e, i) => i === index ? { ...e, raw_line: merged } : e);
}

// Місця шаблонів як «пілюлі»: [текст у рядку, підпис, тон, підказка]. Рядок лишається текстом — пілюлі лише показ і вставка.
export const ROLE_SLOTS = [
  ["{Кому}", "Кому", "to", "Адресат; той самий позивний двічі підряд — одне місце"],
  ["{Від}", "Від", "from", "Відправник"],
  ["{Від№}", "Від з №", "from", "Відправник лише з номером зі словника"],
  ["{Ч}", "цифри", "num", "Цифри, що не є номером позивного"],
  ["…", "…", "any", "Будь-які слова й числа; позивні — лише ті, що вже на місцях шаблону"],
  ["*", "будь-що", "any", "Будь-що; позивні тут без ролі"],
  ["{Кому…}", "Кому…", "to", "Будь-що; усі позивні тут — «кому»"],
];
export const PHRASE_SLOTS = [
  ["{П}", "позивний", "to", "Позивний: слово й необов’язковий номер"],
  ["{Ч}", "цифри", "num", "Число чи код"],
  ["{К}", "команда", "from", "Команда зі словника"],
];

// Рядок → частини: { text } або { slot } для відомих місць; невідоме «{…}» лишається текстом.
// slots = "words": кожне слово між комами — окрема пілюля { word }.
export function pillParts(raw, slots) {
  if (slots === "words") return String(raw).split(/[,;]+/).map(w => w.trim()).filter(Boolean).map(word => ({ word }));
  const known = new Map(slots.map(s => [s[0].toLocaleLowerCase("uk"), s]));
  const parts = [];
  let last = 0;
  for (const m of String(raw).matchAll(/\{[^}]*\}|…|\.\.\.|\*/g)) {
    const slot = known.get((m[0] === "..." ? "…" : m[0]).toLocaleLowerCase("uk").replace(/\s+/g, "").replace("...", "…"));
    if (!slot) continue;
    if (m.index > last) parts.push({ text: raw.slice(last, m.index) });
    parts.push({ slot });
    last = m.index + m[0].length;
  }
  if (last < raw.length) parts.push({ text: raw.slice(last) });
  return parts;
}

// Вставити місце в рядок на позиції курсора, з пробілами довкола. → { raw, caret }
export function insertSlot(raw, start, end, token) {
  const before = raw.slice(0, start), after = raw.slice(end);
  const left = before && !/\s$/.test(before) ? " " : "", right = after && !/^[\s,.]/.test(after) ? " " : "";
  const text = `${before}${left}${token}${right}${after}`;
  return { raw: text, caret: before.length + left.length + token.length + right.length };
}
