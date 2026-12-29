// Дані з сервера: один таймер на всю панель замість окремих setTimeout у кожному блоці.
// Ресурс — шлях API з сигналом даних. Опитується, лише доки його показує активна сторінка.
// Однакова відповідь не змінює сигнал, тож нічого не перемальовується й не блимає.
import { createContext, signal, useContext, useEffect } from "./lib.js";
import { request } from "./api.js";

// Сторінка, яку зараз не видно, лишається в DOM (чернетки, розкриті блоки), але не опитує сервер.
export const PageActive = createContext(true);

// Зв'язок із сервером за останнім опитуванням: шапка показує проблему.
export const link = signal({ ok: true, status: null, message: "" });

const resources = new Map();

class Resource {
  constructor(path) {
    this.path = path;
    this.data = signal(undefined);   // undefined — ще не завантажено
    this.error = signal(null);
    this.loadedAt = signal(0);       // час останньої успішної відповіді (для кільця в шапці)
    this.text = null;
    this.at = 0;
    this.users = new Map();          // підписник → інтервал, мс
    this.inflight = null;
    this.again = null;               // запит одразу після поточного (reload)
  }
  get every() { return Math.min(...this.users.values()); }
  load() {
    if (this.inflight) return this.inflight;
    this.inflight = request(this.path).then(value => {
      const text = value instanceof Blob ? null : JSON.stringify(value);
      if (text === null || text !== this.text) { this.text = text; this.data.value = value; }
      this.error.value = null;
      this.loadedAt.value = Date.now();
      if (!link.peek().ok) link.value = { ok: true, status: null, message: "" };
      return value;
    }, error => {
      this.error.value = error;
      link.value = { ok: false, status: error.status || null, message: error.message, path: this.path };
      throw error;
    }).finally(() => { this.at = Date.now(); this.inflight = null; });
    return this.inflight;
  }
  // Після запису: відповідь на запит, що вже летить, може бути ще стара — питаємо ще раз одразу за ним.
  reload() {
    if (!this.inflight) return this.load();
    const next = () => { this.again = null; return this.load(); };
    this.again ||= this.inflight.then(next, next);
    return this.again;
  }
}

export function resource(path) {
  let r = resources.get(path);
  if (!r) { r = new Resource(path); resources.set(path, r); }
  return r;
}

const NONE = new Resource(null);

// useResource("/api/overview", 10000) → { data, error } (сигнали). path=null — нічого не вантажити.
export function useResource(path, every = 10000) {
  const active = useContext(PageActive);
  const r = path ? resource(path) : NONE;
  useEffect(() => {
    if (!path || !active) return;
    const token = {};
    r.users.set(token, every);
    if (Date.now() - r.at >= every && !r.inflight) r.load().catch(() => {});
    return () => r.users.delete(token);
  }, [path, active, every]);
  return r;
}

// Свіжі дані, отримані іншим запитом (напр. /api/devices?fresh=true), — у ресурс без зайвого запиту.
export function put(path, value) {
  const r = resource(path), text = JSON.stringify(value);
  if (text !== r.text) { r.text = text; r.data.value = value; }
  r.at = Date.now();
  r.loadedAt.value = r.at;
}

// Позачергово: після запису чи на вимогу. Повертає проміс із даними.
export const refresh = path => resource(path).reload();
// Усі активні ресурси, що починаються з prefix (напр. "/api/devices").
export function refreshMatching(prefix = "") {
  for (const r of resources.values()) if (r.users.size && r.path.startsWith(prefix)) r.load().catch(() => {});
}

function tick() {
  if (document.visibilityState !== "visible") return;
  const now = Date.now();
  for (const r of resources.values()) {
    if (r.users.size && !r.inflight && now - r.at >= r.every) r.load().catch(() => {});
  }
}
setInterval(tick, 1000).unref?.();   // unref — лише в Node (тести): не тримати процес
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refreshMatching(); });
window.addEventListener("online", () => refreshMatching());
