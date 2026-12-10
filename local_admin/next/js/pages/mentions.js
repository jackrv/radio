// Архів → Вибірки: записи, де згадано слова чи позивні, за період. Знайдене відкривається в архіві разом — для розмітки.
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { navigate } from "../router.js";
import { TimeInput, Timeline, autoSpan, timeValue } from "../timeline.js";

const TERMS_KEY = "radio345:mention-terms", LAST_KEY = "radio345:mention-last-until", HOUR = 3600000;
const ORDERS = [["old", "Від давніх до нових"], ["new", "Від нових до давніх"], ["unreviewed", "Спершу нерозмічені"]];
const PRESETS = [["1h", "1 год"], ["3h", "3 год"], ["12h", "12 год"], ["24h", "24 год"], ["today", "Сьогодні"], ["yesterday", "Учора"], ["7d", "7 днів"], ["last", "Від минулої вибірки"]];

const pad = n => String(n).padStart(2, "0");
const local = ms => { const d = new Date(ms); return { date: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, time: `${pad(d.getHours())}:${pad(d.getMinutes())}` }; };
const stamp = p => { const t = timeValue(p.time); return p.date && t ? new Date(`${p.date}T${t}`).getTime() : NaN; };
const split = text => String(text || "").split(/[,;\n]+/).map(s => s.trim()).filter(Boolean);
const stored = key => { try { return localStorage.getItem(key); } catch (_) { return null; } };
const store = (key, value) => { try { localStorage.setItem(key, value); } catch (_) { /* приватне вікно */ } };
const lastUntil = () => { const v = Number(stored(LAST_KEY)); return v > 0 ? v : null; };

function range(kind) {
  const now = Date.now(), midnight = new Date(now); midnight.setHours(0, 0, 0, 0);
  const ago = { "1h": HOUR, "3h": 3 * HOUR, "12h": 12 * HOUR, "24h": 24 * HOUR, "7d": 168 * HOUR }[kind];
  if (ago) return [now - ago, now + 60000];
  if (kind === "today") return [+midnight, now + 60000];
  if (kind === "yesterday") return [+midnight - 24 * HOUR, +midnight];
  if (kind === "last") { const last = lastUntil(); return last ? [last, now + 60000] : null; }
  return null;
}

function unique(list) {
  const seen = new Set();
  return list.filter(t => { const k = t.toLocaleLowerCase("uk"); if (seen.has(k)) return false; seen.add(k); return true; });
}

// Дата й час одного краю періоду: день назад/вперед кліком, час — полем з розумним введенням.
function Edge({ title, name, value, onChange, now }) {
  function step(delta) {
    const d = new Date(`${value.date || local(Date.now()).date}T00:00`); d.setDate(d.getDate() + delta);
    onChange({ ...value, date: local(+d).date });
  }
  return html`<fieldset class="edge">
    <legend>${title}${now && html` · <button type="button" class="link-button" title="Поставити поточний час" onClick=${() => onChange(local(Date.now() + 60000))}>зараз</button>`}</legend>
    <div class="edge-fields">
      <button type="button" class="day-step" title="На день раніше" aria-label=${`${name}: на день раніше`} onClick=${() => step(-1)}>‹</button>
      <input type="date" required lang="uk-UA" aria-label=${`${name}: дата`} value=${value.date} onInput=${e => onChange({ ...value, date: e.currentTarget.value })} />
      <button type="button" class="day-step" title="На день пізніше" aria-label=${`${name}: на день пізніше`} onClick=${() => step(1)}>›</button>
      <${TimeInput} name=${name} value=${value.time} onChange=${time => onChange({ ...value, time })} />
    </div>
  </fieldset>`;
}

export default function Mentions({ active }) {
  const [terms, setTerms] = useState(() => unique(split(stored(TERMS_KEY))));
  const [typing, setTyping] = useState("");
  const [since, setSince] = useState(() => local(Date.now() - 24 * HOUR));
  const [until, setUntil] = useState(() => local(Date.now() + 60000));
  const [preset, setPreset] = useState(null);
  const [order, setOrder] = useState("old");
  const [span, setSpan] = useState(null);   // null — межі шкали за початком періоду
  const [result, setResult] = useState(null);   // { selection, total, items }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [, setTick] = useState(0);
  const revision = useRef(0), input = useRef(null);
  const resultRef = useRef(result); resultRef.current = result;

  const all = (extra = typing) => unique([...terms, ...split(extra)]);
  function commit(extra = typing) {
    const next = all(extra);
    setTerms(next); setTyping(""); store(TERMS_KEY, next.join(", "));
    return next;
  }
  function remove(term) {
    const next = terms.filter(t => t !== term);
    setTerms(next); store(TERMS_KEY, next.join(", ")); input.current?.focus();
  }

  async function search(range = [stamp(since), stamp(until)], sort = order) {
    const list = commit();
    if (!list.length) { setError("Додайте хоча б одну згадку."); input.current?.focus(); return; }
    if (!Number.isFinite(range[0]) || !Number.isFinite(range[1])) { setError("Укажіть дату й час від 00:00 до 23:59, наприклад 09:26."); return; }
    const mine = ++revision.current;
    setBusy(true); setError("");
    store(LAST_KEY, String(Math.min(range[1], Date.now()))); setTick(t => t + 1);
    try {
      const r = await request("/api/mentions", "POST", { terms: list.join(", "), since: range[0] / 1000, until: range[1] / 1000, order: sort });
      if (mine === revision.current) setResult({ selection: r.selection, total: r.total, items: r.items, order: sort });
    } catch (e) { if (mine === revision.current) setError(e.message); }
    finally { if (mine === revision.current) setBusy(false); }
  }
  // Той самий знімок (зафіксований період) — без нового пошуку за зміненою чернеткою.
  async function page(offset, sort = resultRef.current.order) {
    const r0 = resultRef.current, mine = ++revision.current;
    setBusy(true);
    try {
      const r = await request(`/api/mentions?selection=${encodeURIComponent(r0.selection)}&offset=${offset}&limit=100&order=${sort}`);
      if (mine !== revision.current) return;
      setResult(prev => ({ ...prev, total: r.total, order: sort, items: offset ? [...prev.items, ...r.items.filter(i => !prev.items.some(p => p.id === i.id))] : r.items }));
    } catch (e) { if (mine === revision.current) setError(e.message); }
    finally { if (mine === revision.current) setBusy(false); }
  }
  // Після розмітки в архіві колишня згадка могла стати шумом — перечитуємо знімок при поверненні.
  const wasActive = useRef(active);
  useEffect(() => { if (active && !wasActive.current && resultRef.current?.selection) page(0); wasActive.current = active; }, [active]);

  function pick(kind) {
    const r = range(kind); if (!r) return;
    setSince(local(r[0])); setUntil(local(r[1])); setPreset(kind); setSpan(null);
    if (all().length) search(r);
  }
  function changeOrder(value) {
    setOrder(value);
    if (resultRef.current?.selection) page(0, value);
    else if (resultRef.current) search(undefined, value);
  }
  const last = lastUntil();
  const items = result?.items || [];

  return html`<div class="mentions-page">
    <form class="panel mention-form" onSubmit=${e => { e.preventDefault(); search(); }}>
      <div class="mention-terms">
        <span class="field-title">Що шукаємо</span>
        <div class="term-line" onClick=${e => { if (e.target === e.currentTarget) input.current?.focus(); }}>
          ${terms.map(t => html`<button type="button" key=${t} class="term-pill" title="Прибрати згадку" aria-label=${`Прибрати згадку: ${t}`} onClick=${() => remove(t)}>${t}<span aria-hidden="true">×</span></button>`)}
          <input ref=${input} type="text" class="term-input" placeholder="＋ Слово або фраза" autocomplete="off" aria-label="Згадки" value=${typing}
            onInput=${e => { const v = e.currentTarget.value; if (/[,;\n]/.test(v)) commit(v); else setTyping(v); }}
            onKeyDown=${e => {
              if (!e.isComposing && [",", ";"].includes(e.key)) { e.preventDefault(); commit(); }
              else if (e.key === "Backspace" && !typing && terms.length) remove(terms.at(-1));
            }}
            onPaste=${e => { const t = e.clipboardData?.getData("text"); if (t && /[,;\n]/.test(t)) { e.preventDefault(); commit(typing + t); } }}
            onBlur=${() => typing.trim() && commit()} />
        </div>
        <small class="muted">Enter — знайти, кома — додати ще, × — прибрати. Список зберігається.</small>
      </div>
      <div class="mention-period">
        <span class="field-title">Період</span>
        <div class="preset-row">
          ${PRESETS.map(([kind, title]) => html`<button type="button" key=${kind} class=${`preset${preset === kind ? " on" : ""}`}
            disabled=${kind === "last" && !last} onClick=${() => pick(kind)}
            title=${kind !== "last" ? "Підставити період і знайти" : last ? `Від ${new Date(last).toLocaleString("uk-UA", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })} (кінець минулої вибірки) до зараз` : "Ще не було вибірки в цьому браузері"}>${title}</button>`)}
        </div>
        <${Timeline} since=${stamp(since)} until=${stamp(until)} terms=${terms.join(", ")} span=${span || autoSpan(stamp(since))} onSpan=${setSpan}
          onChange=${([a, b]) => { setSince(local(a)); setUntil(local(b)); setPreset(null); }} onCommit=${r => { if (all().length) search(r); }} />
        <div class="edges">
          <${Edge} title="Від" name="Початок періоду" value=${since} onChange=${v => { setSince(v); setPreset(null); }} />
          <span class="edge-dash" aria-hidden="true">→</span>
          <${Edge} title="До" name="Кінець періоду" value=${until} now onChange=${v => { setUntil(v); setPreset(null); }} />
        </div>
      </div>
      <div class="mention-submit">
        <select aria-label="Порядок часу" value=${order} onChange=${e => changeOrder(e.currentTarget.value)}>
          ${ORDERS.map(([v, t]) => html`<option key=${v} value=${v}>${t}</option>`)}</select>
        <button type="submit" class="primary" disabled=${busy}>${busy ? "Шукаю…" : "Знайти"}</button>
      </div>
    </form>

    ${error && html`<p class="mention-error" role="alert">${error}</p>`}
    ${!result ? html`<p class="muted mention-intro">Укажіть згадки й період. Знайдені записи можна відкрити разом в архіві для розмітки.</p>`
      : html`<section class="panel mention-found">
        <header class="found-head">
          <div>
            <h2>Знайдено ${result.total}${items.length < result.total ? html` <span class="muted">· показано ${items.length}</span>` : ""}</h2>
            <p class="muted small">${result.order === "unreviewed" ? "Спершу нерозмічені; у кожній групі — за часом." : "За вибраним порядком часу."}
              Шум і кімнату виключено. Період зафіксовано на час пошуку.</p>
          </div>
          <button type="button" class="primary" disabled=${!result.selection || !result.total}
            onClick=${() => navigate("recordings", { params: { selection: result.selection, kind: "all", period: "", order: result.order === "new" ? "new" : "old" } })}>
            Відкрити вибірку в архіві →</button>
        </header>
        <div class="found-rows">
          ${!items.length && html`<p class="muted">Нічого не знайдено. Спробуйте довший період або інше написання.</p>`}
          ${items.map(item => {
            const when = new Date(item.created * 1000);
            return html`<article key=${item.id} class=${`found-row${item.reviewed ? " reviewed" : ""}`}>
              <time datetime=${when.toISOString()}><b>${when.toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" })}</b>
                <small>${pad(when.getSeconds())}</small><span>${when.toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit" })}</span></time>
              <div class="found-body">
                <p>${item.text}</p>
                <div class="found-tags">
                  <span class=${`chip ${item.reviewed ? "ok" : "warn"}`}>${item.reviewed ? "Розмічено" : "Не розмічено"}</span>
                  ${item.mentions.map(t => html`<span class="chip" key=${t}>${t}</span>`)}
                </div>
              </div>
              <button type="button" class="ghost small-button" onClick=${() => navigate("recordings", { params: { q: item.id } })}>Розмітити →</button>
            </article>`;
          })}
        </div>
        ${items.length < result.total && html`<button type="button" class="ghost wide" disabled=${busy} onClick=${() => page(items.length)}>Показати ще · ${result.total - items.length}</button>`}
      </section>`}
  </div>`;
}
