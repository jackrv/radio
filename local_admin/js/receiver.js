// Приймач: кнопка стану в шапці (пауза ↔ приймання) і повзунок паузи мікрофона.
import { html, signal, useEffect, useRef, useState } from "./lib.js";
import { request } from "./api.js";
import { refresh, resource, useResource } from "./store.js";
import { note } from "./ui.js";

const OVERVIEW = "/api/overview";
const PAUSE = "/api/receiver-pause";
export const receiverTone = state => (state === "listening" ? "ok" : state === "paused" ? "warn" : "bad");

// Остання обрана тривалість паузи — для кнопки в шапці.
let pauseMinutes = (() => { try { return Number(localStorage.getItem("radio345:pause-minutes")) || 15; } catch (_) { return 15; } })();

async function setPause(minutes) {
  const state = await refresh(PAUSE);
  await request(PAUSE, "PUT", { minutes, expected_revision: state.revision });
  if (minutes) {
    pauseMinutes = minutes;
    try { localStorage.setItem("radio345:pause-minutes", String(minutes)); } catch (_) { /* приватне вікно */ }
  }
  await refresh(PAUSE);
  note(minutes ? `Мікрофон закрито на ${minutes} хв.` : "Приймання відновлено.");
}

// Поки команда виконується, кнопка показує дію й не реагує; знімається, щойно приймач у потрібному стані.
const pending = signal(null);

export function PauseToggle() {
  const overview = useResource(OVERVIEW, 10000);
  const state = overview.data.value?.receiver;
  const wait = pending.value;
  useEffect(() => {
    if (!wait) return;
    if (state === wait.target || Date.now() > wait.until) {
      if (state !== wait.target) note("Приймач поки не відповів — стан оновиться сам.");
      pending.value = null;
      return;
    }
    const timer = setInterval(() => refresh(OVERVIEW).catch(() => {}), 1500);
    return () => clearInterval(timer);
  }, [wait, state]);
  async function toggle() {
    if (pending.peek()) return;
    if (state === "stopped" || state === "offline") {
      note("Приймач не працює. Запустіть служби: ./r345 up (на Pi — systemctl).");
      return;
    }
    pending.value = { text: state === "paused" ? "Відновлюю…" : "Ставлю на паузу…", target: null, until: Date.now() + 15000 };
    try {
      const resume = (await refresh(PAUSE)).pause_requested;
      pending.value = { text: resume ? "Відновлюю…" : "Ставлю на паузу…", target: resume ? "listening" : "paused", until: Date.now() + 20000 };
      await setPause(resume ? 0 : pauseMinutes);
    } catch (error) { pending.value = null; note(error.message); }
  }
  // Лише дія: стан показує плашка поруч (health.js). Немає приймача — кнопки немає.
  const act = wait ? null : state === "listening" ? "pause" : state === "paused" ? "play" : null;
  if (!act && !wait) return null;
  const what = wait ? wait.text : act === "pause" ? `Пауза приймання на ${pauseMinutes} хв` : "Відновити приймання";
  return html`<button type="button" class=${`air-toggle${wait ? " busy" : ""}${act === "play" ? " paused" : ""}`} disabled=${Boolean(wait)} aria-busy=${Boolean(wait)}
    onClick=${toggle} title=${what} aria-label=${what}>
    <svg viewBox="0 0 12 12" width="11" height="11" aria-hidden="true">${act === "play" || wait
      ? html`<path d="M3 1.8v8.4L10.4 6z" fill="currentColor" />` : html`<path d="M3 2v8M9 2v8" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" />`}</svg>
  </button>`;
}

// Потягнули й відпустили — пауза на стільки хвилин; на паузі повзунок сам повзе до нуля. 0 — відновити.
export function PauseSlider() {
  const pause = useResource(PAUSE, 15000);
  const p = pause.data.value;
  const [dragging, setDragging] = useState(null);   // хвилини під пальцем, поки тягнуть
  const [, setTick] = useState(0);
  const deadline = useRef(0);
  useEffect(() => { deadline.current = Date.now() + (p?.remaining_seconds || 0) * 1000; }, [p, pause.loadedAt.value]);
  useEffect(() => { const timer = setInterval(() => setTick(t => t + 1), 1000); return () => clearInterval(timer); }, []);
  const left = Math.max(0, (deadline.current - Date.now()) / 1000);
  const on = Boolean(p?.pause_requested && left > 0);
  const minutes = dragging ?? (on ? left / 60 : 0);
  const active = dragging === null ? on : dragging > 0;
  const label = dragging !== null ? (dragging ? `${dragging} хв` : on ? "відновити" : "потягніть →")
    : on ? `ще ${Math.floor(left / 60)}:${String(Math.floor(left % 60)).padStart(2, "0")}` : "потягніть →";
  async function release(event) {
    const value = Math.round(Number(event.currentTarget.value));
    setDragging(null);
    if (!value && !on) return;
    try { await setPause(value); } catch (error) { note(error.message); }
  }
  return html`<div class="pause-slider">
    <div class="pause-head">⏸ Пауза приймання</div>
    <div class="pause-bar">
      <input type="range" min="0" max="60" step="any" value=${minutes} aria-label="Пауза приймання, хвилин"
        class=${active ? "active" : ""} style=${{ "--fill": `${Math.min(100, (minutes / 60) * 100)}%` }}
        onInput=${event => setDragging(Math.round(Number(event.currentTarget.value)))} onChange=${release} />
      <b class=${`pause-value${active ? " active" : ""}`}>${p ? label : "—"}</b>
    </div>
    <div class="pause-scale"><span>0</span><span>15</span><span>30</span><span>45</span><span>60 хв</span></div>
  </div>`;
}

// Рядок про служби — лише коли щось зупинено; назви процесів людською мовою.
const PROCESS = { node: "приймач", asr: "розпізнавання", api: "Mini App", panel: "панель", tunnel: "тунель", worker: "Whisper на Mac" };
export function LauncherLine() {
  const s = useResource("/api/launcher", 30000).data.value;
  if (!s?.stopped?.length) return null;
  return html`<span class="small warn-text" title=${`Зупинені процеси: ${s.stopped.join(", ")}`}>Не працює: <b>${s.stopped.map(p => PROCESS[p] || p).join(", ")}</b></span>`;
}

export const overviewResource = () => resource(OVERVIEW);
