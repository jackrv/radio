// «Налаштування → Пороги»: одна сторінка, розділи в порядку обробки фрази, одна кнопка «Зберегти» вгорі.
// Чернетка зберігається окремо від даних сервера: оновлення за таймером не скидає незбережене.
import { html, useEffect, useMemo, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { navigate, route } from "../router.js";
import { ActionButton, Chip, Pending, note } from "../ui.js";
import { Icon } from "../icons.js";
import { CHOICES, ELSEWHERE, FILTER_OF, HELP, SECTIONS, SLIDERS, fieldId, labelOf } from "../settings-meta.js";

const RUNTIME = "/api/runtime-settings", SUMMARY = "/api/summary", STATS = "/api/filter-stats";
const VERDICT = { off: ["bad", "вимкнути"], relax: ["warn", "послабити"], keep: ["ok", "працює"], label: ["", "мало розмітки"], info: ["warn", "втрачене мовлення"] };
const decimals = step => (String(step).split(".")[1] || "").length;
const show = (value, limits) => (limits.type === "text" ? (value ? `«${value}»` : "порожньо") : limits.type === "str" ? CHOICES[value] || value
  : limits.type === "bool" ? (value ? "так" : "ні") : String(value).replace(".", ","));
// Значення поля для збереження: числа з рядка введення, решта як є.
const parse = (value, limits) => (limits.type === "int" ? parseInt(value, 10) : limits.type === "float" ? Number(value) : value);
const AFTER = { node: "вузла", tunnel: "тунелю", api: "API" };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function FilterChip({ stats, status }) {
  const f = stats?.filters?.find(x => x.status === status);
  if (!f) return null;
  const [tone, word] = VERDICT[f.verdict] || ["", f.verdict];
  const title = `Шкода ${f.lost}, користь ${f.caught}, не розмічено ${f.unlabelled}` +
    (f.verdict === "label" ? `. Для вердикту розмітьте ще ${f.need} з відкинутого.` : "") + (f.note ? `. ${f.note}` : "");
  return html`<${Chip} tone=${tone} title=${title}>${f.title}: ${f.dropped} за ${stats.days} діб · ${word}<//>`;
}

function Control({ spec, value, set }) {
  const { limits, key, label } = spec;
  if (limits.type === "bool") return html`<label class="toggle" aria-label=${label}>
    <input type="checkbox" checked=${Boolean(value)} onChange=${e => set(e.currentTarget.checked)} /><span class="toggle-track"></span></label>`;
  if (limits.type === "str") return html`<span class="seg choice">${limits.choices.map(choice => html`<button type="button" key=${choice}
    class=${choice === value ? "on" : ""} aria-pressed=${choice === value} onClick=${() => set(choice)}>${CHOICES[choice] || choice}</button>`)}</span>`;
  if (limits.type === "text") return html`<input type="text" class="setting-text-input" maxlength=${limits.max} value=${value}
    aria-label=${label} onInput=${e => set(e.currentTarget.value)} />`;
  const slide = SLIDERS[key];
  const step = limits.type === "int" ? "1" : limits.max <= 1 ? "0.001" : "0.01";
  const number = Number(value);
  return html`<span class="number-control">
    ${slide && html`<input type="range" class="setting-range" min=${slide[0]} max=${slide[1]} step=${slide[2]} value=${number} aria-label=${label}
      style=${`--fill:${Math.min(100, Math.max(0, ((number - slide[0]) / (slide[1] - slide[0])) * 100))}%`}
      onInput=${e => set(Number(e.currentTarget.value).toFixed(decimals(slide[2])).replace(/\.?0+$/, "") || "0")} />`}
    <input type="number" required min=${limits.min} max=${limits.max} step=${step} value=${value} aria-label=${label}
      onInput=${e => set(e.currentTarget.value)} />
  </span>`;
}

function Field({ spec, value, dirty, set, reset, stats }) {
  const { limits, fallback, saved, source, key } = spec;
  const changed = fallback !== undefined && !same(saved, fallback);
  return html`<div id=${fieldId(key)} class=${`setting-row${changed ? " changed" : ""}${dirty ? " dirty" : ""}`}>
    <div class="setting-text">
      <span class="setting-name" title=${HELP[key] || key}>${spec.label}</span>
      <span class="setting-hint">
        ${source === "restart" && html`<span class="restart-mark" title="Діє лише після перезапуску приймача">⟳ після перезапуску</span>`}
        ${spec.after && html`<span class="restart-mark" title=${`Діє після перезапуску служби ${AFTER[spec.after] || spec.after}`}>⟳ після перезапуску ${AFTER[spec.after] || spec.after}</span>`}
        ${fallback !== undefined && html`<span>${changed ? "змінено · " : ""}типово ${show(fallback, limits)}</span>`}
        ${fallback !== undefined && !same(parse(value, limits), fallback) && html`<button type="button" class="link-button small reset"
          title="Повернути значення з config.py" onClick=${reset}>↺ типове</button>`}
        ${dirty && html`<span class="dirty-mark">не збережено</span>`}
      </span>
      ${FILTER_OF[key] && html`<span class="setting-chips"><${FilterChip} stats=${stats} status=${FILTER_OF[key]} /></span>`}
    </div>
    <div class="setting-control"><${Control} spec=${spec} value=${value} set=${set} /></div>
  </div>`;
}

export default function Settings({ params = {} }) {
  const runtime = useResource(RUNTIME, 15000).data.value;
  const summary = useResource(SUMMARY, 60000).data.value;
  const stats = useResource(STATS, 300000).data.value;
  const [draft, setDraft] = useState({});
  const [query, setQuery] = useState(params.q || "");
  useEffect(() => { if (params.q) setQuery(params.q); }, [params.q]);   // перехід зі звіту впливу правил
  // Один розділ на екрані — без довгої прокрутки; пошук показує збіги з усіх розділів.
  const [current, setCurrent] = useState(() => { try { return localStorage.getItem("radio345:settings-section"); } catch (_) { return null; } });
  const open = id => { setCurrent(id); setQuery(""); try { localStorage.setItem("radio345:settings-section", id); } catch (_) { /* сесія */ } };
  const restart = summary?.settings;

  // Специфікації всіх полів: [розділ, поля]; невідомі ключі — у «Інше».
  const sections = useMemo(() => {
    if (!runtime || !restart) return [];
    const spec = (source, key) => {
      if (source === "runtime") return key in runtime.values ? { source, key, saved: runtime.values[key], fallback: runtime.defaults[key],
        limits: runtime.limits[key], label: labelOf(source, key), after: runtime.restart?.[key] } : null;
      if (!(key in restart.values)) return null;
      const saved = restart.values[key];
      return { source, key, saved, fallback: restart.defaults?.[key], label: labelOf(source, key),
        limits: { type: typeof saved === "boolean" ? "bool" : "int", min: 0 } };
    };
    const known = new Set(SECTIONS.flatMap(s => s.fields.map(([src, key]) => `${src}:${key}`)));
    const rest = [...Object.keys(runtime.values).filter(k => !known.has(`runtime:${k}`) && !ELSEWHERE.has(k)).map(k => ["runtime", k]),
      ...Object.keys(restart.values).filter(k => !known.has(`restart:${k}`)).map(k => ["restart", k])];
    return [...SECTIONS, { id: "other", icon: "more", title: "Інше", about: "", fields: rest }]
      .map(s => ({ ...s, specs: s.fields.map(([src, key]) => spec(src, key)).filter(Boolean) })).filter(s => s.specs.length);
  }, [runtime, restart]);

  const all = sections.flatMap(s => s.specs);
  const id = spec => `${spec.source}:${spec.key}`;
  const valueOf = spec => (id(spec) in draft ? draft[id(spec)] : spec.saved);
  const isDirty = spec => id(spec) in draft && !same(parse(draft[id(spec)], spec.limits), spec.saved);
  const dirty = all.filter(isDirty);
  const invalid = dirty.some(spec => ["int", "float"].includes(spec.limits.type) && !Number.isFinite(parse(draft[id(spec)], spec.limits)));
  const set = spec => value => setDraft(d => ({ ...d, [id(spec)]: value }));
  const reset = spec => () => setDraft(d => ({ ...d, [id(spec)]: spec.fallback }));
  const q = query.trim().toLowerCase();
  const hit = spec => !q || `${spec.label} ${spec.key}`.toLowerCase().includes(q);

  async function save() {
    const changes = { runtime: {}, restart: {} };
    for (const spec of dirty) changes[spec.source][spec.key] = parse(draft[id(spec)], spec.limits);
    const parts = [];
    if (Object.keys(changes.runtime).length) {
      const r = await request(RUNTIME, "PUT", { values: { ...runtime.values, ...changes.runtime }, expected_revision: runtime.revision });
      parts.push(`діє за кілька секунд (ревізія ${r.revision})`);
    }
    if (Object.keys(changes.restart).length) {
      await request("/api/settings", "PUT", { values: { ...restart.values, ...changes.restart }, expected_revision: restart.revision });
      parts.push("поля ⟳ — після перезапуску приймача");
    }
    await Promise.all([refresh(RUNTIME), refresh(SUMMARY)]);
    setDraft({});
    note(`Збережено: ${parts.join("; ")}.`);
  }

  const a = runtime?.applied || {}, live = a.receiver === "listening" || a.receiver === "paused";
  const applied = !runtime ? "" : !live ? "Приймач не працює — значення застосуються під час запуску."
    : a.revision === runtime.revision ? "Приймач уже використовує збережені значення." : "Приймач підхопить збережене за кілька секунд.";
  const shownId = sections.some(s => s.id === current) ? current : sections[0]?.id;
  // Перехід із загального пошуку (#set-KEY) — відкрити розділ із цим параметром.
  const anchor = route.value.anchor;
  useEffect(() => {
    const key = anchor?.startsWith("set-") ? anchor.slice(4) : null;
    const owner = key && sections.find(s => s.specs.some(spec => spec.key === key));
    if (owner && owner.id !== shownId) open(owner.id);
  }, [anchor, sections.length]);

  return html`<div class="settings-page">
    <div class="settings-bar">
      <input type="search" class="settings-search" placeholder="Знайти параметр: тиша, RMS, позивний…" aria-label="Знайти параметр"
        value=${query} onInput=${e => setQuery(e.currentTarget.value)} />
      <nav class="settings-nav" aria-label="Розділи налаштувань">
        ${sections.filter(s => s.specs.some(hit)).map(s => html`<button type="button" key=${s.id} aria-pressed=${!q && s.id === shownId}
          class=${`nav-chip${!q && s.id === shownId ? " on" : ""}${s.specs.some(isDirty) ? " dirty" : ""}`} onClick=${() => open(s.id)}>${s.title}</button>`)}
      </nav>
      <span class="settings-save">
        ${dirty.length > 0 && html`<span class="dirty-count">Не збережено: ${dirty.length}</span>`}
        ${dirty.length > 0 && html`<button type="button" class="ghost small-button" onClick=${() => setDraft({})}>Скасувати</button>`}
        <${ActionButton} class="accent-button" busyText="Зберігаю…" disabled=${!dirty.length || invalid} onClick=${save}>Зберегти<//>
      </span>
    </div>
    <p class="muted small settings-status">${applied} Позначка ⟳ — діє лише після перезапуску приймача.${stats?.profile
      ? ` Цифри фільтрів — канал ${stats.profile}, ${stats.days} діб.` : ""}</p>
    ${!sections.length && html`<${Pending} path=${RUNTIME} lines=${6} />`}
    ${sections.filter(section => q || section.id === shownId).map(section => {
      const shown = section.specs.filter(hit);
      if (!shown.length) return null;
      return html`<article class="panel settings-section" id=${`settings-${section.id}`} key=${section.id}>
        <div class="panel-head">
          <h2><${Icon} name=${section.icon} size=${18} />${section.title}</h2>
          ${section.link && html`<button type="button" class="link-button small" onClick=${() => navigate(section.link[0])}>${section.link[1]}</button>`}
        </div>
        ${section.about && html`<p class="muted small section-about">${section.about}</p>`}
        ${section.filters && html`<p class="setting-chips">${section.filters.map(f => html`<${FilterChip} key=${f} stats=${stats} status=${f} />`)}</p>`}
        <div class="settings-fields">
          ${shown.map(spec => html`<${Field} key=${spec.key} spec=${spec} value=${valueOf(spec)} dirty=${isDirty(spec)}
            set=${set(spec)} reset=${reset(spec)} stats=${stats} />`)}
        </div>
      </article>`;
    })}
    ${q && !all.some(hit) && html`<p class="muted">Нічого не знайдено. Спробуйте інше слово чи назву параметра (MIN_RMS).</p>`}
  </div>`;
}
