// Поточна вкладка — сигнал; адреса ?view=… і кнопки «Назад»/«Вперед» браузера.
import { signal } from "./lib.js";
import { TABS, viewFromName } from "./routes.js";

function fromLocation() {
  const query = new URLSearchParams(location.search);
  const view = viewFromName(query.get("view") || "overview");
  query.delete("view");
  return { view, params: Object.fromEntries(query), anchor: null };
}

export const route = signal(fromLocation());
// Прокрутка кожної вкладки: запам'ятовується до перемикання, поки сторінку ще видно.
export const scrollByView = {};
const saveScroll = () => { scrollByView[route.peek().view] = window.scrollY; };
// Остання відкрита вкладка кожного розділу: меню повертає саме туди.
const lastTab = {};

function urlFor(view, params) {
  const query = new URLSearchParams(view === "overview" ? {} : { view });
  for (const [key, value] of Object.entries(params)) query.set(key, value);
  const text = query.toString();
  return location.pathname + (text ? `?${text}` : "");
}

// navigate("codes"), navigate("recordings", { params: { q: "253" } }), navigate("system", { anchor: "telegram" }).
// anchor — id елемента на сторінці: прокрутимо до нього й підсвітимо, щойно з'явиться.
export function navigate(view, { params = {}, anchor = null, replace = false } = {}) {
  view = viewFromName(view);
  const current = route.peek();
  const same = current.view === view && JSON.stringify(current.params) === JSON.stringify(params);
  if (current.view !== view) saveScroll();
  route.value = { view, params, anchor };
  if (TABS[view]) lastTab[TABS[view].section.id] = view;
  if (same && !replace) return;
  history[replace ? "replaceState" : "pushState"]({}, "", urlFor(view, params));
}

export function openSection(section) {
  navigate(lastTab[section.id] || section.tabs[0].id);
}

window.addEventListener("popstate", () => { saveScroll(); route.value = fromLocation(); });
