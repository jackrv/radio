// «Налаштування → Перевірки»: які види «Потребує уваги» шукати у фоні, перевірка зараз, історія рішень «Готово».
import { html, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { JobButton, JobStatus, useServerJob } from "../jobs.js";
import { ActionButton, Empty, Panel, Pending, Row, note } from "../ui.js";
import { Icon } from "../icons.js";
import { stamp } from "../format.js";

const ATTENTION = "/api/attention", RESOLVED = "/api/suggestions/resolved";

function Kind({ kind }) {
  const [busy, setBusy] = useState(false);
  async function toggle(e) {
    const on = e.currentTarget.checked;
    setBusy(true);
    try {
      await request("/api/suggestions/mute", "POST", { kind: kind.kind, muted: !on });
      note(on ? `«${kind.title}» знову перевіряється (з наступною перевіркою).` : `«${kind.title}» більше не перевіряється.`);
      await refresh(ATTENTION);
    } catch (error) { note(error.message); } finally { setBusy(false); }
  }
  return html`<label class=${`check-kind${kind.muted ? " off" : ""}`}>
    <span class="toggle"><input type="checkbox" checked=${!kind.muted} disabled=${busy} onChange=${toggle} /><span class="toggle-track"></span></span>
    <span>${kind.title}</span>
  </label>`;
}

function History({ open }) {
  const history = useResource(open ? RESOLVED : null, 60000).data.value;
  if (!history) return html`<${Pending} path=${RESOLVED} lines=${2} />`;
  async function restore(key) {
    await request("/api/suggestions/restore", "POST", { keys: [key] });
    await Promise.all([refresh(RESOLVED), refresh(ATTENTION)]);
    note("Повернуто на перевірку.");
  }
  return html`
    <p class="muted small">${history.total ? `Рішень збережено: ${history.total}. Показано останні ${history.items.length}. «Готово» — рішення оператора, а не автоматичне виправлення.`
      : "Рішень ще немає."}</p>
    <div class="rows compact">${history.items.map(entry => html`<${Row} key=${entry.key} icon=${html`<${Icon} name="check" size=${16} />`}
      title=${entry.title || entry.kind} text=${stamp(entry.at)}>
      <${ActionButton} class="ghost small-button" onClick=${() => restore(entry.key)}>Повернути на перевірку<//><//>`)}</div>`;
}

export default function Checks() {
  const a = useResource(ATTENTION, 60000).data.value;
  const [open, setOpen] = useState(false);
  const task = useServerJob({ kind: "suggestions", start: () => request("/api/suggestions/refresh", "POST"), onDone: () => refresh(ATTENTION) });
  const r = task.job?.status === "done" ? task.job.result : null;
  const kinds = a?.suggestion_kinds || [];
  const on = kinds.filter(k => !k.muted).length;
  return html`<div class="checks-page">
    <${Panel} id="attention-settings" title=${html`<${Icon} name="check" size=${18} />Перевірки «Потребує уваги»`}
      actions=${html`<${JobButton} task=${task} title="Перевірити всі ввімкнені види зараз (фоново — раз на 30 хв)">Перевірити зараз<//>`}>
      <p class="muted small">Вимкнений вид не перевіряється у фоні й не з’являється в «Потребує уваги». «Готово» ховає лише поточні знахідки;
        нові того ж виду з’являться знову. Увімкнено: ${on} з ${kinds.length}.</p>
      <${JobStatus} task=${task} done=${r && html`<p class="ok-text small">Перевірено: пропозицій ${r.total}, нових ${r.new}.</p>`} />
      ${!a ? html`<${Pending} path=${ATTENTION} lines=${2} />` : kinds.length ? html`<div class="check-kinds">${kinds.map(k => html`<${Kind} key=${k.kind} kind=${k} />`)}</div>`
        : html`<${Empty}>Видів перевірок немає.<//>`}
      <details id="attention-history" class="apron-details" onToggle=${e => setOpen(e.currentTarget.open)}>
        <summary>Історія рішень оператора${a?.suggestions_hidden ? ` (${a.suggestions_hidden})` : ""}</summary>
        ${open && html`<${History} open=${open} />`}
      </details>
    <//>
  </div>`;
}
