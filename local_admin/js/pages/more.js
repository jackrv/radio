// «Ще» (телефон): усі розділи й вкладки одним списком, пауза мікрофона й стан служб. Звичайна сторінка, не спливне вікно.
import { html } from "../lib.js";
import { SECTIONS } from "../routes.js";
import { navigate } from "../router.js";
import { LauncherLine, PauseSlider } from "../receiver.js";
import { Icon } from "../icons.js";

export default function More() {
  return html`<div class="more-page">
    <article class="panel" id="pause"><${PauseSlider} /><p class="more-launcher"><${LauncherLine} /></p></article>
    <article class="panel more-sections">
      ${SECTIONS.map(section => html`<section class="more-section" key=${section.id}>
        <h2><${Icon} name=${section.id} />${section.title}</h2>
        <div class="more-links">
          ${section.tabs.map(tab => html`<button type="button" key=${tab.id} class="more-link" onClick=${() => navigate(tab.id)}>
            ${section.tabs.length > 1 ? tab.title : "Відкрити"}<span aria-hidden="true">›</span></button>`)}
        </div>
      </section>`)}
    </article>
  </div>`;
}
