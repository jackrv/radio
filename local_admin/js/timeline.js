// Період на шкалі: стовпчики — мовлення (і збіги зі згадками), виділення тягнуть мишею чи пальцем.
// Поле часу приймає «926», «0926», «9:26», «9.26», «17» — без спливних вікон.
import { html, useEffect, useRef, useState } from "./lib.js";
import { request } from "./api.js";

export function timeValue(value) {
  const text = String(value || "").trim();
  let h, m;
  const sep = /^(\d{1,2})\s*[:.\-\s]\s*(\d{1,2})$/.exec(text);
  if (sep) { h = sep[1]; m = sep[2].padStart(2, "0"); }
  else if (/^\d{1,4}$/.test(text)) {
    if (text.length <= 2) { h = text; m = "00"; } else { h = text.slice(0, -2); m = text.slice(-2); }
  } else return "";
  if (Number(h) > 23 || Number(m) > 59) return "";
  return `${String(Number(h)).padStart(2, "0")}:${m}`;
}

export function TimeInput({ value, onChange, name }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const valid = timeValue(text);
  const apply = e => { const v = timeValue(e.currentTarget.value); if (v) { setText(v); if (v !== value) onChange(v); } };
  return html`<input type="text" inputmode="numeric" class=${`time-input${text && !valid ? " invalid" : ""}`} placeholder="ГГ:ХХ" autocomplete="off"
    aria-label=${`${name}: час`} title="Час: 09:26, 0926, 926 або 9 (= 09:00)" value=${text}
    onInput=${e => setText(e.currentTarget.value)} onBlur=${apply} onKeyDown=${e => { if (e.key === "Enter") apply(e); }} />`;
}

const H = 3600000, D = 24 * H;
// Межі шкали: найменша, що вміщує початок періоду.
export const SPANS = [
  { key: "day", title: "Доба", ms: D, buckets: 96, snap: 5 * 60000, tick: 3 * H },
  { key: "3d", title: "3 дні", ms: 3 * D, buckets: 72, snap: 15 * 60000, tick: 12 * H },
  { key: "week", title: "Тиждень", ms: 7 * D, buckets: 84, snap: 30 * 60000, tick: D },
  { key: "month", title: "Місяць", ms: 30 * D, buckets: 90, snap: H, tick: 5 * D },
];
const pad = n => String(n).padStart(2, "0");
const hourCeil = ms => { const d = new Date(ms); d.setMinutes(0, 0, 0); return +d + H; };
const tickLabel = (ms, span) => { const d = new Date(ms);
  return span.key === "day" ? `${pad(d.getHours())}:00` : span.key === "3d" && d.getHours() ? `${pad(d.getHours())}:00` : `${pad(d.getDate())}.${pad(d.getMonth() + 1)}`; };
const stamp = ms => { const d = new Date(ms); return `${pad(d.getDate())}.${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };

export function autoSpan(since, now = Date.now()) {
  // Запас у годину: «24 год» від поточної хвилини лишається на шкалі «Доба».
  return SPANS.find(s => hourCeil(now) - s.ms - H <= since) || SPANS.at(-1);
}

export function Timeline({ since, until, terms, span, onSpan, onChange, onCommit, children, lead }) {
  const [end, setEnd] = useState(() => hourCeil(Date.now()));
  const start = end - span.ms;
  const [data, setData] = useState(null);
  const [drag, setDragState] = useState(null);   // { mode, a, b, from, origin }
  const dragRef = useRef(null);   // події вказівника швидші за перемальовування
  const setDrag = next => { dragRef.current = typeof next === "function" ? next(dragRef.current) : next; setDragState(dragRef.current); };
  const box = useRef(null);
  // Шкала доходить до поточної години; раз на хвилину — свіжі стовпчики.
  useEffect(() => {
    let stop = false;
    const load = async () => {
      const now = hourCeil(Date.now()); setEnd(now);
      try {
        const q = new URLSearchParams({ since: String((now - span.ms) / 1000), until: String(now / 1000), buckets: String(span.buckets), terms });
        const r = await request(`/api/mentions/activity?${q}`);
        if (!stop) setData(r);
      } catch (_) { if (!stop) setData(null); }
    };
    load();
    const timer = setInterval(load, 60000);
    return () => { stop = true; clearInterval(timer); };
  }, [span.key, terms]);

  const a = drag ? drag.a : since, b = drag ? drag.b : until;
  const pos = t => Math.max(0, Math.min(100, ((t - start) / span.ms) * 100));
  const at = e => { const r = box.current.getBoundingClientRect(); return start + Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * span.ms; };
  const snap = t => Math.round(t / span.snap) * span.snap;
  function down(e) {
    if (e.button !== 0) return;
    const t = at(e), r = box.current.getBoundingClientRect(), px = ms => ((ms - start) / span.ms) * r.width + r.left;
    const near = x => Math.abs(e.clientX - px(x)) <= 12;
    // Вузьке виділення тягнеться цілим; у широкому протягування малює нове.
    const mode = near(b) ? "b" : near(a) ? "a" : t > a && t < b && b - a < span.ms * 0.6 ? "move" : "new";
    try { box.current.setPointerCapture(e.pointerId); } catch (_) { /* указівник уже відпущено */ }
    e.preventDefault();
    setDrag({ mode, a: mode === "new" ? snap(t) : a, b: mode === "new" ? snap(t) : b, from: t, origin: [a, b] });
  }
  function move(e) {
    if (!dragRef.current) return;
    const t = at(e);
    setDrag(d => {
      if (d.mode === "a") return { ...d, a: Math.min(snap(t), d.b - span.snap) };
      if (d.mode === "b") return { ...d, b: Math.max(snap(t), d.a + span.snap) };
      if (d.mode === "new") { const x = snap(t), y = snap(d.from); return { ...d, a: Math.min(x, y), b: Math.max(x, y) }; }
      const shift = snap(t - d.from), len = d.origin[1] - d.origin[0];
      const na = Math.max(start, Math.min(end - len, d.origin[0] + shift));
      return { ...d, a: na, b: na + len };
    });
  }
  function up() {
    const d = dragRef.current;
    if (!d) return;
    setDrag(null);
    let [na, nb] = [d.a, d.b];
    if (nb - na < span.snap) { na = snap(d.from) - span.ms / 48; nb = snap(d.from) + span.ms / 48; }   // клік без протягування — вікно навколо
    onChange([na, nb]); onCommit([na, nb]);
  }
  const key = e => {
    const k = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (!k) return;
    e.preventDefault();
    const shift = k * span.snap * (e.shiftKey ? 12 : 1);
    onChange([since + shift, until + shift]);
  };

  const speech = data?.speech || [], hits = data?.hits, max = Math.max(1, ...speech);
  const ticks = [];
  // Поділки від місцевої півночі (не від UTC); дні — через setDate, щоб перехід на літній час не зсував їх.
  const first = new Date(start); first.setHours(0, 0, 0, 0);
  for (const d = first; +d <= end; span.tick >= D ? d.setDate(d.getDate() + span.tick / D) : d.setTime(+d + span.tick)) {
    if (+d >= start) ticks.push(+d);
  }
  const total = speech.reduce((x, y) => x + y, 0), found = hits?.reduce((x, y) => x + y, 0);
  const inSel = (() => { if (!data) return null; let s = 0, h = 0;
    speech.forEach((v, i) => { const t = start + (i + .5) * data.step * 1000; if (t >= a && t < b) { s += v; h += hits?.[i] || 0; } }); return { s, h }; })();

  return html`<div class="timeline">
    <div class="timeline-top">
      ${lead}
      <span class="seg timeline-span" role="group" aria-label="Межі шкали">
        ${SPANS.map(s => html`<button type="button" key=${s.key} class=${s.key === span.key ? "on" : ""} aria-pressed=${s.key === span.key} onClick=${() => onSpan(s)}>${s.title}</button>`)}
      </span>
    </div>
    <div class=${`timeline-track${drag ? " dragging" : ""}`} ref=${box} tabindex="0" role="slider" aria-label="Період на шкалі: тягніть, щоб вибрати; стрілки — зсунути"
      aria-valuetext=${`${stamp(a)} — ${stamp(b)}`} onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${() => setDrag(null)} onKeyDown=${key}>
      <div class="timeline-bars">
        ${speech.map((v, i) => html`<span key=${i} class="bar"><i class="bar-speech" style=${{ height: `${v ? Math.max(6, (v / max) * 100) : 0}%` }}></i>
          ${hits?.[i] > 0 && html`<i class="bar-hit" style=${{ height: `${Math.max(10, (hits[i] / max) * 100)}%` }}></i>`}</span>`)}
      </div>
      ${ticks.map(t => html`<span key=${t} class="tick" style=${{ left: `${pos(t)}%` }}></span>`)}
      <div class="timeline-sel" style=${{ left: `${pos(a)}%`, width: `${Math.max(0.4, pos(b) - pos(a))}%` }}>
        <span class="grip grip-a"></span><span class="grip grip-b"></span>
      </div>
    </div>
    <div class="timeline-axis">${ticks.map(t => html`<span key=${t} style=${{ left: `${pos(t)}%` }}>${tickLabel(t, span)}</span>`)}</div>
    <div class="timeline-foot">
      ${children}
      <span class="timeline-legend" title=${`На всій шкалі: мовлення ${total}${hits ? `, згадки ${found}` : ""}`}>
        <span><i class="lg-speech"></i>мовлення ${inSel ? inSel.s : "—"}</span>
        ${hits && html`<span><i class="lg-hit"></i>згадки ${inSel ? inSel.h : "—"}</span>`}
        <span class="muted">у виділенні</span>
      </span>
    </div>
  </div>`;
}
