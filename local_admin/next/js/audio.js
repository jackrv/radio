// Відтворення в панелі: одночасно грає лише один запис, а поки звучить — приймач закриває мікрофон,
// щоб не записати звук із колонок (дублікати в Telegram і архіві). Утримання коротке й поновлюється,
// тож закрита вкладка не лишить приймач вимкненим довше ніж на ~10 с.
import { signal } from "./lib.js";

const HOLD_KEY = "radio345:hold-while-listening";
export const holdEnabled = signal((() => { try { return localStorage.getItem(HOLD_KEY) !== "off"; } catch (_) { return true; } })());
export const holding = signal(false);   // мікрофон зараз закрито, бо грає запис

const playing = new Set();
let timer = null, chain = Promise.resolve();

// Запити строго по черзі: «ще 10 с» не має прийти після відпускання.
function sendHold(seconds, now = false) {
  const put = () => fetch("/api/listening-hold", { method: "PUT", credentials: "same-origin", cache: "no-store", keepalive: true,
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ seconds: Math.max(0, Math.min(120, seconds)) }) })
    .catch(() => { /* приймач не зупиняємо через збій панелі */ });
  if (now) return put();
  chain = chain.then(put);
  return chain;
}
function release() {
  clearInterval(timer); timer = null;
  holding.value = false;
  sendHold(1);   // 1 с на відлуння кімнати
}

export function setHoldEnabled(on) {
  holdEnabled.value = on;
  try { localStorage.setItem(HOLD_KEY, on ? "on" : "off"); } catch (_) { /* лише сесія */ }
  if (!on && playing.size) { playing.clear(); clearInterval(timer); timer = null; holding.value = false; sendHold(0); }
}

export function installAudio() {
  document.addEventListener("play", event => {
    const media = event.target;
    if (!(media instanceof HTMLMediaElement)) return;
    for (const other of document.querySelectorAll("audio, video")) if (other !== media && !other.paused) other.pause();
    if (!holdEnabled.value) return;
    playing.add(media); holding.value = true;
    const left = Number.isFinite(media.duration) ? media.duration - media.currentTime : 10;
    sendHold(Math.min(120, left + 1.5));
    if (!timer) timer = setInterval(() => {
      // Плеєр, прибраний зі сторінки, уже не надсилає «pause»: без цієї перевірки утримання тривало б вічно.
      for (const m of playing) if (m.paused || !m.isConnected) playing.delete(m);
      if (playing.size && holdEnabled.value) sendHold(10); else release();
    }, 4000);
  }, true);
  const stopped = event => { if (!playing.delete(event.target) || playing.size) return; release(); };
  document.addEventListener("pause", stopped, true);
  document.addEventListener("ended", stopped, true);
  window.addEventListener("pagehide", () => { if (playing.size) sendHold(0, true); });
}
