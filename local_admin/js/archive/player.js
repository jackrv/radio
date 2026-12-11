// Плеєр архіву: кнопка, хвиля запису (з самого WAV), час, швидкість. Сам <audio> — у редакторі.
// Хвиля вантажиться, лише коли запис відкрили чи ввімкнули; полотно перемальовується, лише коли зсунувся піксель.
import { html, signal, useEffect, useRef, useState } from "../lib.js";
import { wavPeaks, wavSpeechGuide } from "./wave.js";

export const SPEEDS = ["0.75", "0.85", "1", "1.25", "1.5", "1.75", "2"];
const PREFS = "radio345:review-prefs";
const saved = (() => { try { return JSON.parse(localStorage.getItem(PREFS) || "{}"); } catch (_) { return {}; } })();
// Швидкість і «Далі одразу» — спільні для всіх записів і запам'ятовуються в цьому браузері.
export const prefs = signal({ speed: SPEEDS.includes(String(saved.speed)) ? String(saved.speed) : "1", autoplay: saved.autoplay ?? true });
export function setPrefs(patch) {
  prefs.value = { ...prefs.value, ...patch };
  try { localStorage.setItem(PREFS, JSON.stringify(prefs.value)); } catch (_) { /* сесія */ }
}

const clock = s => (!Number.isFinite(s) ? "0:00" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`);

export function Player({ audio, url, load, onFrame, children }) {
  const canvas = useRef(null), timeRef = useRef(null);
  const [playing, setPlaying] = useState(false);
  const state = useRef({ peaks: null, guide: null, loading: false, duration: NaN, drawn: "", colors: null, frame: 0, blob: null });

  function duration() { const a = audio.current; return a && Number.isFinite(a.duration) ? a.duration : state.current.duration; }
  function draw() {
    const a = audio.current, wave = canvas.current, s = state.current;
    if (!a || !wave) return;
    onFrame?.(a.currentTime || 0, s.guide);
    if (timeRef.current) timeRef.current.textContent = `${clock(a.currentTime)} / ${clock(duration())}`;
    if (!wave.clientWidth) return;
    const ratio = window.devicePixelRatio || 1, w = wave.clientWidth, h = wave.clientHeight;
    if (wave.width !== Math.round(w * ratio)) { wave.width = Math.round(w * ratio); wave.height = Math.round(h * ratio); s.drawn = ""; }
    const progress = duration() > 0 ? Math.min(1, a.currentTime / duration()) : 0;
    const key = `${w}|${h}|${ratio}|${Boolean(s.peaks)}|${Math.round(progress * w)}`;
    if (key === s.drawn) return;
    s.drawn = key;
    if (!s.colors) { const css = getComputedStyle(wave);
      s.colors = { played: css.getPropertyValue("--wave-played").trim() || "#b8ef86", rest: css.getPropertyValue("--wave-rest").trim() || "rgba(160,175,190,.4)" }; }
    const ctx = wave.getContext("2d"); ctx.setTransform(ratio, 0, 0, ratio, 0, 0); ctx.clearRect(0, 0, w, h);
    const n = Math.max(8, Math.floor(w / 3)), values = s.peaks;
    for (let i = 0; i < n; i++) {
      const v = values ? values[Math.min(values.length - 1, Math.floor(i * values.length / n))] : 0.08;
      const bar = Math.max(2, v * (h - 4));
      ctx.fillStyle = (i + 0.5) / n <= progress ? s.colors.played : s.colors.rest;
      ctx.fillRect(i * 3, (h - bar) / 2, 2, bar);
    }
    if (progress > 0) { ctx.fillStyle = s.colors.played; ctx.fillRect(Math.min(w - 2, progress * w), 0, 2, h); }
  }
  async function loadWave() {
    const s = state.current, a = audio.current;
    if (s.peaks || s.loading || !a) return;
    s.loading = true;
    try {
      const buffer = await (await fetch(url, { credentials: "same-origin" })).arrayBuffer();
      s.peaks = wavPeaks(buffer, 240); s.guide = wavSpeechGuide(buffer);
      // Звук — із уже завантаженого файлу, без другого запиту (якщо ще не почали грати).
      if (a.paused && !a.currentTime && !a.readyState) a.src = s.blob = URL.createObjectURL(new Blob([buffer], { type: "audio/wav" }));
      if (buffer.byteLength > 44) s.duration = (buffer.byteLength - 44) / Math.max(1, new DataView(buffer).getUint32(28, true));
    } catch (_) { /* без хвилі — просто смуга */ }
    s.loading = false; s.drawn = ""; draw();
  }

  useEffect(() => { if (load) loadWave(); else draw(); }, [load]);
  useEffect(() => {
    const a = audio.current, s = state.current;
    if (!a) return undefined;
    const tick = () => { draw(); if (!a.paused) s.frame = requestAnimationFrame(tick); };
    const onPlay = () => { setPlaying(true); a.playbackRate = Number(prefs.peek().speed); loadWave(); tick(); };
    const onPause = () => { setPlaying(false); cancelAnimationFrame(s.frame); draw(); };
    const events = [["play", onPlay], ["pause", onPause], ["loadedmetadata", draw], ["seeked", draw], ["ended", onPause], ["timeupdate", draw]];
    for (const [name, fn] of events) a.addEventListener(name, fn);
    const resized = () => { s.colors = null; s.drawn = ""; draw(); };
    window.addEventListener("resize", resized);
    return () => {
      for (const [name, fn] of events) a.removeEventListener(name, fn);
      window.removeEventListener("resize", resized);
      cancelAnimationFrame(s.frame); a.pause();
      if (s.blob) URL.revokeObjectURL(s.blob);
    };
  }, []);
  // Швидкість змінили в будь-якому плеєрі — діє й на цей.
  const speed = prefs.value.speed;
  useEffect(() => { if (audio.current) audio.current.playbackRate = Number(speed); }, [speed]);

  function seek(event) {
    const box = canvas.current.getBoundingClientRect(), r = Math.max(0, Math.min(1, (event.clientX - box.left) / box.width));
    if (duration() > 0) { audio.current.currentTime = r * duration(); draw(); }
  }
  function down(event) {
    seek(event); canvas.current.setPointerCapture?.(event.pointerId);
    const move = e => seek(e), up = () => { canvas.current.removeEventListener("pointermove", move); canvas.current.removeEventListener("pointerup", up); };
    canvas.current.addEventListener("pointermove", move); canvas.current.addEventListener("pointerup", up);
  }
  const toggle = () => { const a = audio.current; if (a.paused) a.play().catch(() => {}); else a.pause(); };
  return html`<div class=${`deck-player${playing ? " playing" : ""}`}>
    <button type="button" class=${`deck-play${playing ? " on" : ""}`} title="Грати / пауза (Пробіл)" aria-label=${playing ? "Пауза" : "Грати"}
      onClick=${toggle}>${playing ? "❚❚" : "▶"}</button>
    <canvas ref=${canvas} class="deck-wave" aria-label="Позиція відтворення — клік, щоб перейти" onPointerDown=${down}></canvas>
    <span ref=${timeRef} class="deck-time">0:00</span>
    <select class="speed-select" title="Швидкість відтворення (клавіші ] і [). Тон голосу не змінюється." aria-label="Швидкість відтворення"
      value=${speed} onChange=${e => { setPrefs({ speed: e.currentTarget.value }); e.currentTarget.blur(); }}>
      ${SPEEDS.map(v => html`<option key=${v} value=${v}>${v.replace(".", ",")}×</option>`)}
    </select>
    ${children}
  </div>`;
}
