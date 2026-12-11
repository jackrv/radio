// «Ще» (телефон): розділи, яких немає в нижньому меню (щоденні вгорі, далі «Обслуговування»), пауза мікрофона й стан служб. Звичайна сторінка, не спливне вікно.
import { html } from "../lib.js";
import { MOBILE_BAR, SECTIONS } from "../routes.js";
import { navigate } from "../router.js";
import { LauncherLine, PauseSlider } from "../receiver.js";
import { Icon } from "../icons.js";

export default function More() {
  return html`<div class="more-page">
    <article class="panel" id="pause"><${PauseSlider} /><p class="more-launcher"><${LauncherLine} /></p></article>
    ${[["", SECTIONS.filter(s => !s.service && !MOBILE_BAR.includes(s.id))], ["Обслуговування", SECTIONS.filter(s => s.service)]].map(([title, list]) =>
      list.length > 0 && html`<article class="panel more-sections" key=${title || "main"}>
      ${title && html`<p class="more-group">${title}</p>`}
      ${list.map(section => html`<section class="more-section" key=${section.id}>
        <h2><${Icon} name=${section.id} />${section.title}</h2>
        <div class="more-links">
          ${section.tabs.map(tab => html`<button type="button" key=${tab.id} class="more-link" onClick=${() => navigate(tab.id)}>
            ${section.tabs.length > 1 ? tab.title : "Відкрити"}<span aria-hidden="true">›</span></button>`)}
        </div>
      </section>`)}
    </article>`)}
  </div>`;
}
