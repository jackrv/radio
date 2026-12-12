// Пошук по всій панелі: розділи, картки, дії, параметри — і записи архіву.
// Вибір веде на вкладку й підсвічує потрібну картку чи поле.
import { html, useEffect, useMemo, useRef, useState } from "./lib.js";
import { SECTIONS } from "./routes.js";
import { navigate, route } from "./router.js";
import { narrow } from "./media.js";
import { SETTINGS_ENTRIES } from "./settings-meta.js";

// Картки й дії всередині вкладок: anchor — id елемента на сторінці.
// Параметри «Порогів» — із settings-meta.js (SETTINGS_ENTRIES).
const ANCHORS = [
  { title: "Пристрій і його служби", view: "system", anchor: "devices", keywords: "pi перезапустити зупинити запустити ефір бот тунель звук гул вхід" },
  { title: "Служби й моделі", view: "system", anchor: "workers", keywords: "whisper модель служби" },
  { title: "Telegram", view: "telegram", keywords: "бот канал повідомлення" },
  { title: "Оновлення коду й системи", view: "system", anchor: "updates", keywords: "github git оновити pi система apt tailscale перезавантаження" },
  { title: "Створити резервну копію бази", view: "backups", anchor: "backup-now", keywords: "бекап backup зберегти" },
  { title: "Усі резервні копії", view: "backups", anchor: "backups", keywords: "бекап backup" },
  { title: "Цілісність аудіоархіву", view: "storage", anchor: "archive-inventory", keywords: "wav індекс звірити" },
  { title: "Автоочищення Telegram", view: "telegram", anchor: "telegram-retention", keywords: "видалення копій години" },
  { title: "Сховище й автоматичне очищення", view: "storage", anchor: "storage-status", keywords: "диск місце" },
  { title: "Неприв’язані профілі Tailscale", view: "users", anchor: "tailscale-users", keywords: "гість прив'язати" },
  { title: "Додати користувача", view: "users", anchor: "user-add", keywords: "новий доступ" },
  // На комп'ютері повзунок у бічному меню (лишаємось на вкладці), на телефоні — на сторінці «Ще».
  { title: "Пауза приймання", view: null, mobileView: "more", path: "Меню", anchor: "pause", keywords: "призупинити приймач тиша" },
  // Окремі списки «Фільтрів тексту» й словники — одразу потрібний список.
  ...[["blacklist", "Фрази-галюцинації", "чорний список whisper"], ["short_garbage", "Короткий шум", "шум кхм"], ["aliases", "Аліаси тексту", "заміни варіанти"],
    ["callsign_aliases", "Аліаси позивних", "почутий варіант"], ["phrase_patterns", "Шаблони фраз", "передача {п}"], ["role_patterns", "Шаблони ролей", "ролі кому від"],
    ["service_words", "Службові слова", "прийом службові захищені"],
    ["phrase_templates", "Шаблони зворотів", "обороти м'які"], ["whisper_prompt", "Підказка Whisper", "prompt"]]
    .map(([list, title, keywords]) => ({ title, view: "texts", params: { list }, keywords: `фільтри тексту ${keywords}` })),
  ...[["callsigns", "Словник позивних", "позивні номери"], ["commands", "Словник команд", "команди"], ["telegram", "Telegram /watch", "підписники watch"]]
    .map(([list, title, keywords]) => ({ title, view: "dictionaries", params: { list }, keywords: `словники ${keywords}` })),
  { title: "Історія рішень оператора", view: "checks", anchor: "attention-history", keywords: "готово потребує уваги" },
];
export { SETTINGS_ENTRIES };

const norm = text => String(text || "").toLowerCase().replace(/[’'`ʼ]/g, "").replace(/ё/g, "е");

function entries() {
  const tabs = SECTIONS.flatMap(section => section.tabs.map(tab => ({
    title: section.tabs.length > 1 ? tab.title : section.title, path: section.title, view: tab.id,
    keywords: `${section.title} ${tab.keywords || ""}`,
  })));
  const titleOf = Object.fromEntries(SECTIONS.flatMap(s => s.tabs.map(t => [t.id, s.tabs.length > 1 ? `${s.title} → ${t.title}` : s.title])));
  const anchors = [...ANCHORS, ...SETTINGS_ENTRIES].map(e => ({ ...e, path: e.path || titleOf[e.view] || "" }));
  return [...tabs, ...anchors].map(e => ({ ...e, hay: norm(`${e.title} ${e.keywords || ""} ${e.path}`), name: norm(e.title) }));
}

export function find(query, list = entries()) {
  const words = norm(query).split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const found = list.filter(e => words.every(w => e.hay.includes(w))).map(e => ({
    ...e, score: (e.name.startsWith(words[0]) ? 3 : 0) + (e.name.includes(words[0]) ? 2 : 0) + (e.anchor ? 0 : 1),
  }));
  found.sort((a, b) => b.score - a.score || a.title.localeCompare(b.title, "uk"));
  // Схоже на ідентифікатор запису (1a2b3c4d, №253) — архів першим.
  const archive = { title: `Шукати в архіві: «${query.trim()}»`, path: "Архів → Записи", view: "recordings", params: { q: query.trim().slice(0, 200) } };
  const looksLikeRecord = /^(№?\s*\d+|[0-9a-f]{6,})$/i.test(query.trim());
  return looksLikeRecord ? [archive, ...found.slice(0, 7)] : [...found.slice(0, 7), archive];
}

export function GlobalSearch() {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [index, setIndex] = useState(0);
  const input = useRef(null);
  const list = useMemo(() => entries(), [open]);
  const results = useMemo(() => find(query, list), [query, list]);
  useEffect(() => setIndex(0), [query]);
  // «/» або ⌘K — до пошуку з будь-якого місця, крім полів вводу.
  useEffect(() => {
    function key(event) {
      const typing = event.target.closest?.("input, textarea, select, [contenteditable=true]");
      if ((event.key === "k" && (event.metaKey || event.ctrlKey)) || (event.key === "/" && !typing)) {
        event.preventDefault();
        input.current?.focus();
        input.current?.select();
      }
    }
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);
  function go(entry) {
    if (!entry) return;
    const view = entry.view ?? (narrow.peek() ? entry.mobileView : route.peek().view);
    const params = entry.view === null && !narrow.peek() ? route.peek().params : entry.params || {};
    navigate(view, { params, anchor: entry.anchor || null });
    setQuery(""); setOpen(false);
    input.current?.blur();
  }
  function keydown(event) {
    if (event.key === "ArrowDown") { event.preventDefault(); setIndex(i => Math.min(results.length - 1, i + 1)); }
    else if (event.key === "ArrowUp") { event.preventDefault(); setIndex(i => Math.max(0, i - 1)); }
    else if (event.key === "Enter") { event.preventDefault(); go(results[index]); }
    else if (event.key === "Escape") { setQuery(""); input.current?.blur(); }
  }
  const shown = open && results.length > 0;
  return html`<div class=${`global-search${shown ? " open" : ""}`}>
    <input ref=${input} type="search" value=${query} placeholder="Пошук: розділ, параметр, дія, запис"
      aria-label="Пошук по панелі" aria-expanded=${shown} aria-controls="search-results" autocomplete="off"
      onInput=${e => { setQuery(e.currentTarget.value); setOpen(true); }} onFocus=${() => setOpen(true)}
      onBlur=${() => setTimeout(() => setOpen(false), 150)} onKeyDown=${keydown} />
    <kbd class="search-hint" aria-hidden="true">/</kbd>
    ${shown && html`<ul id="search-results" class="search-results" role="listbox">
      ${results.map((entry, n) => html`<li key=${`${entry.view}:${entry.anchor || ""}:${entry.title}`} role="option" aria-selected=${n === index}
        class=${n === index ? "active" : ""} onMouseDown=${e => { e.preventDefault(); go(entry); }} onMouseEnter=${() => setIndex(n)}>
        <b>${entry.title}</b><span>${entry.path}</span>
      </li>`)}
    </ul>`}
  </div>`;
}
