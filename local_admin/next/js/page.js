// Сторінка вкладки: модуль вантажиться при першому відкритті й далі лишається в DOM прихованим —
// чернетки, розкриті блоки й фокус зберігаються самі; опитування сервера — лише поки її видно.
import { html, h, useEffect, useLayoutEffect, useState } from "./lib.js";
import { PageActive } from "./store.js";
import { scrollByView } from "./router.js";
import { TABS } from "./routes.js";
import { flash } from "./ui.js";

// Вкладки, уже перенесені в нову панель (модуль pages/<page>.js). Решта — посилання на стару.
const PORTED = new Set(["overview", "recordings", "mentions", "dictionaries", "codes", "texts", "learning", "quality", "experiments", "settings", "checks", "more", "system", "telegram", "flow", "backups", "storage", "sessions", "users", "activity", "preview"]);
// Нові вкладки, яких у старій панелі немає окремо.
const OLD_VIEW = { backups: "storage", telegram: "system" };

function NotPorted({ view }) {
  const tab = TABS[view];
  return html`<article class="panel not-ported">
    <h2>${tab?.title || view}</h2>
    <p class="muted">Цю вкладку ще переносять у нову панель.</p>
    <a class="button ghost" href=${`/?view=${OLD_VIEW[view] || view}`}>Відкрити в старій панелі</a>
  </article>`;
}

// Модулі сторінок: завантажені тримаємо, щоб перше відкриття вкладки не блимало «Завантаження…».
const modules = new Map();
const loadPage = page => {
  if (!modules.has(page)) modules.set(page, import(`./pages/${page}.js`).then(m => { modules.set(page, m); return m; }));
  return Promise.resolve(modules.get(page));
};
// Після старту, у вільний час, — решта сторінок по черзі; мережа й процесор вільні для поточної.
export function prefetchPages() {
  const queue = [...PORTED];
  const next = () => { const page = queue.shift(); if (page) loadPage(page).catch(() => {}).finally(() => setTimeout(next, 150)); };
  setTimeout(() => (window.requestIdleCallback || (f => f()))(next), 1500);
}

export function Page({ view, page, active, anchor, params }) {
  const ready = modules.get(page);
  const [module, setModule] = useState(() => (ready && !(ready instanceof Promise) ? ready : null));
  const [failed, setFailed] = useState(null);
  useEffect(() => {
    if (!PORTED.has(page) || module) return;
    loadPage(page).then(setModule, setFailed);
  }, [page]);
  // Повернення на вкладку — туди ж, де її залишили.
  useLayoutEffect(() => { if (active) window.scrollTo({ top: scrollByView[view] || 0, behavior: "instant" }); }, [active]);
  // Ціль пошуку може з'явитися не одразу (дані ще вантажаться): чекаємо до 4 с.
  useEffect(() => {
    if (!active || !anchor) return;
    let tries = 0;
    const timer = setInterval(() => {
      const element = document.getElementById(anchor);
      if ((element && element.offsetParent !== null) || ++tries > 40) {
        clearInterval(timer);
        if (element) flash(element);
      }
    }, 100);
    return () => clearInterval(timer);
  }, [active, anchor]);
  let body;
  if (!PORTED.has(page)) body = html`<${NotPorted} view=${view} />`;
  else if (failed) body = html`<p class="alert">Не вдалося завантажити сторінку: ${failed.message}</p>`;
  else if (!module) body = html`<p class="muted loading">Завантаження…</p>`;
  else body = h(module.default, { params, active });
  return html`<section class="page" data-view=${view} hidden=${!active}>
    <${PageActive.Provider} value=${active}>${body}<//>
  </section>`;
}
