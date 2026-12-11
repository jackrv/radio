// Сторінка вкладки: модуль вантажиться при першому відкритті й далі лишається в DOM прихованим —
// чернетки, розкриті блоки й фокус зберігаються самі; опитування сервера — лише поки її видно.
import { html, h, useEffect, useLayoutEffect, useState } from "./lib.js";
import { PageActive } from "./store.js";
import { scrollByView } from "./router.js";
import { TABS } from "./routes.js";
import { Loading, flash } from "./ui.js";

// Модулі сторінок: завантажені тримаємо, щоб перше відкриття вкладки не блимало «Завантаження…».
const modules = new Map();
const loadPage = page => {
  if (!modules.has(page)) modules.set(page, import(`./pages/${page}.js`).then(m => { modules.set(page, m); return m; }));
  return Promise.resolve(modules.get(page));
};
// Після старту, у вільний час, — решта сторінок по черзі; мережа й процесор вільні для поточної.
export function prefetchPages() {
  const queue = [...new Set(Object.values(TABS).map(t => t.page))];
  const next = () => { const page = queue.shift(); if (page) loadPage(page).catch(() => {}).finally(() => setTimeout(next, 150)); };
  setTimeout(() => (window.requestIdleCallback || (f => f()))(next), 1500);
}

export function Page({ view, page, active, anchor, params }) {
  const ready = modules.get(page);
  const [module, setModule] = useState(() => (ready && !(ready instanceof Promise) ? ready : null));
  const [failed, setFailed] = useState(null);
  useEffect(() => {
    if (module) return;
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
  if (failed) body = html`<p class="alert">Не вдалося завантажити сторінку: ${failed.message}</p>`;
  else if (!module) body = html`<div class="loading"><${Loading} lines=${4} /></div>`;
  else body = h(module.default, { params, active });
  return html`<section class="page" data-view=${view} hidden=${!active}>
    <${PageActive.Provider} value=${active}>${body}<//>
  </section>`;
}
