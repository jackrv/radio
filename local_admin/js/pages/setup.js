// «Налаштування → Майстер»: стан кроків першого ввімкнення Pi (/api/setup). Лише показує: на робочій Pi
// усі кроки «готово», нічого не змінюється. Дії кроків додаються по одному.
import { html } from "../lib.js";
import { useResource } from "../store.js";
import { Chip, Meter, Panel, Row } from "../ui.js";
import { Icon } from "../icons.js";

const ICONS = { wifi: "network", tailscale: "tunnel", update: "code", database: "data", telegram: "telegram", sound: "wave" };
const STATE = {
  done: ["ok", "готово"], todo: ["warn", "потрібно"], skip: ["", "не для цього пристрою"], unknown: ["bad", "невідомо"],
};

function Step({ step, index }) {
  const [tone, label] = STATE[step.state] || STATE.unknown;
  return html`<${Row} tone=${tone} icon=${html`<${Icon} name=${ICONS[step.id] || "check"} size=${18} />`}
    title=${`${index + 1}. ${step.title}`} text=${step.summary}>
    <${Chip} tone=${tone}>${label}<//>
  <//>`;
}

function Sources({ sources }) {
  const keys = list => list.length ? html`<span class="stat-row">${list.map(k => html`<${Chip} mono key=${k}>${k}<//>`)}</span>`
    : html`<span class="muted small">немає</span>`;
  return html`<${Panel} title=${html`<${Icon} name="settings" size=${18} />Звідки беруться налаштування`}>
    <p class="muted small">Мета — усе в базі й панелі, без ручних файлів. Тут видно, що ще лежить у <code>.env</code>.</p>
    <div class="rows compact">
      <${Row} tone=${sources.env.length ? "warn" : "ok"} title="У .env — перенести в майстер чи панель"
        text=${sources.env.map(e => e.value === "задано" ? `${e.key}: задано` : e.key).join(" · ") || "нічого"} />
      <${Row} title="Інше в .env" text="технічне або ще не розібране">${keys(sources.env_other)}<//>
      <${Row} tone="ok" title="Змінено в панелі (база)" text=${`${sources.database.length} відрізняються від типових`} />
    </div>
  <//>`;
}

export default function Setup() {
  const res = useResource("/api/setup", 15000);
  const s = res.data.value;
  if (!s) return html`<div class="data-page"><${Panel} title="Майстер першого ввімкнення">
    <p class="muted">${res.error.value ? `Стан недоступний. ${res.error.value.message}` : "Завантаження…"}</p><//></div>`;
  const counted = s.steps.filter(x => x.state !== "skip");
  const done = counted.filter(x => x.state === "done").length;
  return html`<div class="data-page">
    <${Panel} id="setup-status" class="storage-hero" title=${html`<${Icon} name="check" size=${18} />Майстер першого ввімкнення`}>
      <${Meter} label=${s.host} text=${`${done} з ${counted.length}`} share=${counted.length ? done / counted.length : 0}
        tone=${s.ready ? "" : "warn"} />
      <p class="muted small">${s.ready ? "Усе налаштовано. Майстер лише показує стан і нічого не змінює."
        : "Кроки з позначкою «потрібно» ще не налаштовані. Дії кроків з'являтимуться тут."}</p>
      <div class="rows">${s.steps.map((step, i) => html`<${Step} key=${step.id + i} step=${step} index=${i} />`)}</div>
    <//>
    <${Sources} sources=${s.sources} />
  </div>`;
}
