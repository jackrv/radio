// Підсвітка фону панелі, поки рація приймає: той самий знак «air», що на схемі «Потік» (/api/flow).
// Опитування раз на секунду, лише коли вкладка видима; схована вкладка не тримає зонд сервера.
import { request } from "./api.js";

const EVERY_MS = 1000;

export function watchAir(target = document.body) {
  let timer = null, stopped = false;
  const set = on => target.classList.toggle("on-air", on);
  async function tick() {
    timer = null;
    if (stopped || document.hidden) return;
    try {
      const flow = await request("/api/flow");
      set(flow?.data?.air === true && (flow.age_s == null || flow.age_s < 5));
    } catch (_) {
      set(false);   // немає даних — без підсвітки
    }
    if (!stopped && !document.hidden) timer = setTimeout(tick, EVERY_MS);
  }
  const visible = () => { if (document.hidden) set(false); else if (!timer) tick(); };
  document.addEventListener("visibilitychange", visible);
  tick();
  return () => { stopped = true; clearTimeout(timer); document.removeEventListener("visibilitychange", visible); set(false); };
}
