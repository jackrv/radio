// Поле часу з циферблатом (правило панелі: циферблат замість сітки). Час — місцевий, «ГГ:ХХ».
import { html, useEffect, useRef, useState } from "./lib.js";

export function timeValue(value) {
  const text = String(value || "").trim();
  const parts = /^(\d{1,2}):(\d{2})$/.exec(text) || /^(\d{1,2})(\d{2})$/.exec(text);
  if (!parts || Number(parts[1]) > 23 || Number(parts[2]) > 59) return "";
  return `${parts[1].padStart(2, "0")}:${parts[2]}`;
}

// Точка на циферблаті → значення: годинник 24 год — зовні 1–12, усередині 13–00.
export function dialValue(part, x, y, size) {
  if (!Number.isFinite(size) || size <= 0) return null;
  const dx = x - size / 2, dy = y - size / 2, radius = Math.hypot(dx, dy);
  if (radius < size * 0.13 || radius > size * 0.55) return null;
  const turn = (Math.atan2(dx, -dy) + Math.PI * 2) % (Math.PI * 2);
  if (part === "minute") return Math.round((turn * 60) / (Math.PI * 2)) % 60;
  const hour = Math.round((turn * 12) / (Math.PI * 2)) % 12;
  return radius < size * 0.365 ? (hour === 0 ? 0 : hour + 12) : hour === 0 ? 12 : hour;
}

const HOURS = Array.from({ length: 24 }, (_, i) => i), MINUTES = Array.from({ length: 12 }, (_, i) => i * 5);
const inner = h => h === 0 || h > 12;
const at = (angle, radius) => ({ left: `${50 + Math.sin((angle * Math.PI) / 180) * radius}%`, top: `${50 - Math.cos((angle * Math.PI) / 180) * radius}%` });

export function TimeField({ value, onChange, name }) {
  const [part, setPart] = useState("hour");
  const [open, setOpen] = useState(false);
  const popup = useRef(null), toggle = useRef(null), face = useRef(null), drag = useRef(null);
  const valid = timeValue(value);
  const current = valid || "00:00", hour = Number(current.slice(0, 2)), minute = Number(current.slice(3));
  const selected = part === "hour" ? hour : minute;

  function set(v) {
    const text = String(v).padStart(2, "0");
    onChange(part === "hour" ? `${text}:${current.slice(3)}` : `${current.slice(0, 2)}:${text}`);
  }
  function close(focus) {
    drag.current = null;
    if (popup.current?.matches?.(":popover-open")) popup.current.hidePopover();
    setOpen(false);
    if (focus) toggle.current?.focus({ preventScroll: true });
  }
  const finish = () => { if (part === "hour") { setPart("minute"); face.current?.focus({ preventScroll: true }); } else close(true); };
  function place() {
    const a = toggle.current.getBoundingClientRect(), p = popup.current, r = p.getBoundingClientRect();
    p.style.left = `${Math.max(12, Math.min(a.right - r.width, innerWidth - r.width - 12))}px`;
    p.style.top = `${a.bottom + 8 + r.height <= innerHeight - 12 ? a.bottom + 8 : Math.max(12, Math.min(a.top - r.height - 8, innerHeight - r.height - 12))}px`;
  }
  function show() {
    if (open) { close(false); return; }
    setPart("hour"); setOpen(true);
    popup.current.showPopover?.();
    requestAnimationFrame(place);
  }
  useEffect(() => {
    if (!open) return undefined;
    const scroll = e => { if (!popup.current?.contains(e.target)) close(false); };
    document.addEventListener("scroll", scroll, true); addEventListener("resize", place);
    return () => { document.removeEventListener("scroll", scroll, true); removeEventListener("resize", place); };
  }, [open]);

  const pointer = e => { const r = face.current.getBoundingClientRect(); return dialValue(part, e.clientX - r.left, e.clientY - r.top, r.width); };
  const down = e => {
    if (e.button !== 0) return;
    const v = pointer(e); if (v === null) return;
    e.preventDefault(); drag.current = value; face.current.setPointerCapture(e.pointerId); set(v);
  };
  const move = e => { if (drag.current !== null) { const v = pointer(e); if (v !== null) set(v); } };
  const up = e => { if (drag.current === null) return; drag.current = null; face.current.releasePointerCapture?.(e.pointerId); finish(); };
  const cancel = () => { if (drag.current !== null) { onChange(drag.current); drag.current = null; } };
  const key = e => {
    const max = part === "hour" ? 23 : 59;
    if (["ArrowUp", "ArrowRight", "ArrowDown", "ArrowLeft", "Home", "End"].includes(e.key)) {
      e.preventDefault();
      set(e.key === "Home" ? 0 : e.key === "End" ? max : (selected + (["ArrowUp", "ArrowRight"].includes(e.key) ? 1 : max)) % (max + 1));
    } else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); finish(); }
  };
  const handAngle = part === "hour" ? (hour % 12) * 30 : minute * 6, handLen = part === "hour" && inner(hour) ? 29.5 : 43;

  return html`<span class="time-field">
    <input type="text" inputmode="numeric" placeholder="ГГ:ХХ" autocomplete="off" required aria-label=${`${name}: час`} title="Час у форматі 09:26 або 0926"
      class=${value && !valid ? "invalid" : ""} value=${value} onInput=${e => onChange(e.currentTarget.value)}
      onBlur=${e => { const v = timeValue(e.currentTarget.value); if (v && v !== value) onChange(v); }} />
    <button type="button" ref=${toggle} class="time-toggle" title="Вибрати час" aria-label=${`${name}: вибрати час`} aria-haspopup="dialog" aria-expanded=${open}
      onClick=${show}>◷</button>
    <div ref=${popup} class="time-popover" popover="auto" role="dialog" aria-label=${`${name}: вибір часу`}
      onToggle=${e => { if (e.newState === "closed") setOpen(false); }} onKeyDown=${e => { if (e.key === "Escape") { e.preventDefault(); close(true); } }}>
      <div class="time-heading">
        <span class="dial-time">
          <button type="button" class=${part === "hour" ? "on" : ""} aria-pressed=${part === "hour"} aria-label="Обрати годину" onClick=${() => setPart("hour")}>${current.slice(0, 2)}</button>
          <span>:</span>
          <button type="button" class=${part === "minute" ? "on" : ""} aria-pressed=${part === "minute"} aria-label="Обрати хвилини" onClick=${() => setPart("minute")}>${current.slice(3)}</button>
        </span>
        <button type="button" class="ghost small-button" onClick=${() => close(true)}>Готово</button>
      </div>
      <p class="muted small">${part === "hour" ? "Оберіть годину" : "Оберіть хвилини"}</p>
      <div ref=${face} class="dial" tabindex="0" role="slider" aria-label=${`${name}: ${part === "hour" ? "години" : "хвилини"}`}
        aria-valuemin="0" aria-valuemax=${part === "hour" ? 23 : 59} aria-valuenow=${selected}
        onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${cancel} onKeyDown=${key}>
        ${part === "minute" && html`<div class="dial-ticks">${Array.from({ length: 60 }, (_, i) => html`<i key=${i} style=${{ transform: `rotate(${i * 6}deg)` }}></i>`)}</div>`}
        <span class="dial-hand" style=${{ transform: `rotate(${handAngle}deg)`, height: `${handLen}%` }}></span>
        ${(part === "hour" ? HOURS : MINUTES).map(v => {
          const angle = part === "hour" ? (v % 12) * 30 : v * 6, radius = part === "hour" && inner(v) ? 29.5 : 43;
          return html`<span key=${v} aria-hidden="true" class=${`dial-number${radius < 40 ? " inner" : ""}${v === selected ? " on" : ""}`}
            style=${at(angle, radius)}>${String(v).padStart(2, "0")}</span>`;
        })}
        <span class="dial-center"></span>
      </div>
      <p class="muted small">${part === "hour" ? "Зовні 1–12, усередині 13–00." : "Клацніть або перетягніть стрілку."}</p>
    </div>
  </span>`;
}
