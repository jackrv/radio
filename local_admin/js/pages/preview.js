// «Люди → Mini App»: справжній Mini App очима вибраної ролі; запис сервер забороняє.
import { html, useState } from "../lib.js";
import { ROLES } from "../people.js";

const KEY = "radio345:preview-role";
const ABOUT = {
  viewer: "лише стан приймача. Журнал, аудіо й сповіщення недоступні.",
  editor: "журнал фраз, аудіо, виправлення й особистий режим сповіщень.",
  admin: "те саме, що редактор, і пауза приймача. Словники, навчання й користувачі — лише в цій панелі.",
};

export default function Preview({ active }) {
  const [role, setRole] = useState(() => { try { return localStorage.getItem(KEY) || "editor"; } catch (_) { return "editor"; } });
  const pick = value => { setRole(value); try { localStorage.setItem(KEY, value); } catch (_) { /* сесія */ } };
  return html`<div class="preview-page">
    <div class="preview-side">
      <div class="seg choice" role="tablist" aria-label="Роль">${["viewer", "editor", "admin"].map(k => html`<button type="button" key=${k}
        role="tab" aria-selected=${role === k} class=${role === k ? "on" : ""} onClick=${() => pick(k)}>${ROLES[k]}</button>`)}</div>
      <p class="small"><b>${ROLES[role]}:</b> ${ABOUT[role]}</p>
      <p class="muted small">Справжні дані з правами вибраної ролі; будь-який запис тут заборонено сервером.</p>
    </div>
    ${active !== false && html`<iframe class="phone-preview" title="Перегляд Mini App" src=${`/preview/${role}/`}></iframe>`}
  </div>`;
}
