// Каркас панелі: бічне меню (комп'ютер) або нижнє (телефон), шапка з пошуком і станом, вкладки, сторінки.
import { html, useEffect, useRef, useState } from "./lib.js";
import { MOBILE_BAR, SECTION, SECTIONS, TABS } from "./routes.js";
import { navigate, openSection, route } from "./router.js";
import { link, useResource } from "./store.js";
import { narrow } from "./media.js";
import { archiveDrafts } from "./badges.js";
import { Toast } from "./ui.js";
import { GlobalSearch } from "./search.js";
import { LauncherLine, PauseSlider, ReceiverPill } from "./receiver.js";
import { Page } from "./page.js";
import { ago, now } from "./format.js";
import { Emblem } from "./emblem.js";
import { Icon } from "./icons.js";

const sectionOf = view => (view === "more" ? null : TABS[view]?.section);

// Позначки біля «Архів»: ефір без розмітки за 24 год і незбережені картки.
function ArchiveBadges() {
  const todo = useResource("/api/attention", 30000).data.value?.unlabeled_radio_24h || 0;
  const drafts = archiveDrafts.value;
  return html`
    ${todo > 0 && html`<b class="todo-count" title=${`Ефір за останні 24 год, ще не розмічено: ${todo}`}>${todo > 99 ? "99+" : todo}</b>`}
    ${drafts > 0 && html`<b class="draft-count" title=${`Незбережених карток: ${drafts}`}>${drafts}</b>`}`;
}

function NavButton({ section, current, compact }) {
  const active = current?.id === section.id;
  return html`<button type="button" class=${active ? "active" : ""} aria-current=${active ? "page" : undefined}
    title=${compact ? section.title : undefined} onClick=${() => openSection(section)}>
    <span class="nav-icon"><${Icon} name=${section.id} size=${24} /></span><span class="nav-label">${section.title}</span>
    ${section.id === "archive" && html`<${ArchiveBadges} />`}
  </button>`;
}

// «Обслуговування» — рідкі розділи. Згорнуто, доки не потрібно; відкрито, якщо поточна сторінка всередині.
const MAIN = SECTIONS.filter(s => !s.service), SERVICE = SECTIONS.filter(s => s.service);
function ServiceGroup({ current, compact }) {
  const inside = Boolean(current?.service);
  const [open, setOpen] = useState(() => localStorage.getItem("radio345:service-nav") === "open");
  useEffect(() => { try { localStorage.setItem("radio345:service-nav", open ? "open" : "closed"); } catch (_) { /* приватне вікно */ } }, [open]);
  const shown = open || inside || compact;
  return html`<div class=${`nav-group${shown ? " open" : ""}`}>
    ${compact ? html`<hr class="nav-sep" />` : html`<button type="button" class="nav-group-toggle" aria-expanded=${shown} disabled=${inside}
      title=${inside ? "Поточна сторінка — тут" : shown ? "Згорнути" : "Люди, служби, дані, налаштування, лабораторія"}
      onClick=${() => setOpen(o => !o)}><span>Обслуговування</span><span class="nav-chev" aria-hidden="true">›</span></button>`}
    ${shown && SERVICE.map(section => html`<${NavButton} key=${section.id} section=${section} current=${current} compact=${compact} />`)}
  </div>`;
}

function Sidebar({ current }) {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("radio345:sidebar") === "collapsed");
  useEffect(() => {
    document.documentElement.classList.toggle("sidebar-collapsed", collapsed);
    try { localStorage.setItem("radio345:sidebar", collapsed ? "collapsed" : "open"); } catch (_) { /* приватне вікно */ }
  }, [collapsed]);
  return html`<aside class="sidebar">
    <button type="button" class="brand" aria-expanded=${!collapsed} title=${collapsed ? "Розгорнути меню" : "Згорнути меню"}
      onClick=${() => setCollapsed(c => !c)}>
      <${Emblem} />
      <span class="brand-text"><span class="title">Radio <b>345</b></span><span class="overline">локальна панель</span></span>
    </button>
    <nav class="side-nav" aria-label="Розділи">
      ${MAIN.map(section => html`<${NavButton} key=${section.id} section=${section} current=${current} compact=${collapsed} />`)}
      <${ServiceGroup} current=${current} compact=${collapsed} />
    </nav>
    <div class="sidebar-foot" id="pause">
      <${LauncherLine} />
      <${PauseSlider} />
    </div>
  </aside>`;
}

function BottomBar({ current, view }) {
  return html`<nav class="bottom-bar" aria-label="Розділи">
    ${MOBILE_BAR.map(id => html`<${NavButton} key=${id} section=${SECTION[id]} current=${current} />`)}
    <button type="button" class=${view === "more" ? "active" : ""} aria-current=${view === "more" ? "page" : undefined}
      onClick=${() => navigate("more")}><span class="nav-icon"><${Icon} name="more" size=${24} /></span><span class="nav-label">Ще</span></button>
  </nav>`;
}

// Плашка в шапці — лише коли є проблема: немає зв'язку, сесія завершилась, застаріла діагностика.
function HeaderAlert() {
  const overview = useResource("/api/overview", 10000).data.value;
  const problem = link.value;
  let text = "", title = "";
  if (!problem.ok && !problem.status) {
    text = "Немає зв’язку · повтор…";
    title = `Панель не відповідає (зв’язок, сон Mac чи перезапуск служб). Повторюємо автоматично.\n${problem.message}`;
  } else if (!problem.ok && [401, 403].includes(problem.status)) {
    text = "Сесія панелі завершилась · оновіть сторінку";
    title = `Сервер відповів ${problem.status}: панель, імовірно, перезапускали.\n${problem.message}`;
  } else if (!problem.ok) {
    text = "Помилка оновлення";
    title = `Сервер відповів ${problem.status} на ${problem.path}; приймач і решта панелі можуть працювати.\n${problem.message}`;
  } else if (overview) {
    const updated = overview.diagnostics?.updated_at, age = updated ? now() - updated : null;
    if (["listening", "paused"].includes(overview.receiver) && age !== null && age > 120) {
      text = `Діагностика застаріла · ${ago(age)}`;
      title = "Приймач працює, але його діагностика не оновлювалась понад 2 хв. Подробиці — у «Служби».";
    }
  }
  return text ? html`<span class="header-alert" title=${title}>${text}</span>` : null;
}

export function Shell() {
  const { view, anchor, params } = route.value;
  const current = sectionOf(view);
  const phone = narrow.value;
  // Відкриті вкладки лишаються змонтованими (прихованими): так зберігаються чернетки.
  const [visited, setVisited] = useState(() => [view]);
  useEffect(() => { if (!visited.includes(view)) setVisited(list => [...list, view]); }, [view]);
  const pages = visited.includes(view) ? visited : [...visited, view];
  // Прихована сторінка зберігає параметри, з якими її відкривали востаннє.
  const paramsBy = useRef({});
  paramsBy.current[view] = params;
  const tabs = current?.tabs || [];
  useEffect(() => {
    document.title = `${view === "more" ? "Ще" : TABS[view]?.title || "Огляд"} · Radio 345`;
  }, [view]);
  return html`<div class=${`shell${phone ? " phone" : ""}`}>
    ${!phone && html`<${Sidebar} current=${current} />`}
    <main class="main">
      <header class="topbar">
        <div class="topbar-row">
          ${phone && html`<button type="button" class="brand brand-mini" title="Огляд" onClick=${() => navigate("overview")}><${Emblem} /></button>`}
          <h1>${view === "more" ? "Ще" : current?.title}</h1>
          <div class="top-status"><${HeaderAlert} /><${ReceiverPill} /></div>
        </div>
        <${GlobalSearch} />
      </header>
      ${tabs.length > 1 && html`<nav class="tabs" aria-label="Вкладки розділу">
        ${tabs.map(tab => html`<button type="button" key=${tab.id} class=${`tab${tab.id === view ? " active" : ""}`}
          aria-current=${tab.id === view ? "page" : undefined} onClick=${() => navigate(tab.id)}>${tab.title}</button>`)}
      </nav>`}
      <div class="pages">
        ${pages.map(name => html`<${Page} key=${name} view=${name} page=${name === "more" ? "more" : TABS[name].page}
          active=${name === view} anchor=${name === view ? anchor : null} params=${paramsBy.current[name]} />`)}
      </div>
    </main>
    ${phone && html`<${BottomBar} current=${current} view=${view} />`}
    <${Toast} />
  </div>`;
}
