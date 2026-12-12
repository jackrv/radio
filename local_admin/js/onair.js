// Підсвітка фону панелі, поки рація приймає: той самий знак «air», що на схемі «Потік» (/api/flow).
// У тиші — запит раз на секунду; під час прийому — кожен новий знімок (~4 на секунду), щоб сяйво йшло за гучністю.
// Лише коли вкладка видима: схована вкладка не тримає зонд сервера.
import { request } from "./api.js";

const QUIET_MS = 1000;
// Гучність за останню секунду (RMS) → 0…1: −50 дБ і тихіше — 0, −10 дБ — 1.
const loudness = rms => (typeof rms === "number" && rms > 0 ? Math.max(0, Math.min(1, (20 * Math.log10(rms) + 50) / 40)) : 0);

export function watchAir(target = document.body) {
  let timer = null, stopped = false, seq = null, on = false;
  const set = (air, level = 0) => {
    on = air;
    target.classList.toggle("on-air", air);
    target.style.setProperty("--lvl", air ? level.toFixed(2) : "0");
  };
  async function tick() {
    timer = null;
    if (stopped || document.hidden) return;
    try {
      const flow = await request(on && seq !== null ? `/api/flow?after=${seq}` : "/api/flow");
      seq = flow?.seq ?? null;
      const fresh = flow?.age_s == null || flow.age_s < 5;
      set(flow?.data?.air === true && fresh, loudness(flow?.data?.level?.rms));
    } catch (_) {
      set(false);   // немає даних — без підсвітки
    }
    if (!stopped && !document.hidden) timer = setTimeout(tick, on ? 0 : QUIET_MS);
  }
  const visible = () => { if (document.hidden) set(false); else if (!timer) tick(); };
  document.addEventListener("visibilitychange", visible);
  tick();
  return () => { stopped = true; clearTimeout(timer); document.removeEventListener("visibilitychange", visible); set(false); };
}
