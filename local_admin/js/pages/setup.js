// «Налаштування → Майстер»: стан кроків першого ввімкнення Pi (/api/setup). На робочій Pi усі кроки
// «готово», нічого не змінюється. mode="setup" — та сама сторінка в режимі налаштування свіжої Pi
// (server/setup_mode.py, домашня мережа до Tailscale): там доступна лише дія «Підключити Tailscale».
import { html, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { useResource } from "../store.js";
import { ActionButton, Chip, Meter, Panel, Row } from "../ui.js";
import { Icon } from "../icons.js";

const ICONS = { wifi: "network", tailscale: "tunnel", update: "code", database: "data", telegram: "telegram", sound: "wave" };
const STATE = {
  done: ["ok", "готово"], todo: ["warn", "потрібно"], skip: ["", "не для цього пристрою"], unknown: ["bad", "невідомо"],
};

// Вхід Tailscale з режиму налаштування: посилання на вхід, потім — посилання на панель із ключем.
function TailscaleLogin() {
  const [t, setT] = useState(null);
  const poll = () => request("/api/setup/tailscale").then(setT, () => {});
  useEffect(() => { poll(); const id = setInterval(poll, 3000); return () => clearInterval(id); }, []);
  if (t?.panel_url) return html`<p class="ok-text small">Tailscale підключено. Далі — у панелі:${" "}
    <a href=${t.panel_url}><b>відкрити панель</b></a>. Збережіть посилання: у ньому ключ доступу.</p>`;
  if (t?.state === "Running") return html`<p class="muted small">Tailscale підключено. Посилання на панель — на пристрої, з якого натиснули «Підключити».</p>`;
  return html`<div class="setup-action" style="padding:2px 12px 6px">
    ${t?.auth_url ? html`<p class="small">Увійдіть в обліковий запис Tailscale:${" "}
        <a href=${t.auth_url} target="_blank" rel="noopener"><b>${t.auth_url}</b></a></p>
        <p class="muted small">Після входу сторінка сама покаже посилання на панель. У консолі Tailscale для цього пристрою вимкніть «Key expiry».</p>`
      : t?.started ? html`<p class="muted small">Чекаємо посилання для входу…</p>`
      : html`<p class="muted small">Pi під'єднається до вашої мережі Tailscale; панель далі буде доступна лише через неї.</p>`}
    ${!t?.auth_url && html`<${ActionButton} busyText="Запускаємо…" onClick=${() => request("/api/setup/tailscale", "POST").then(setT)}>Підключити Tailscale<//>`}
  </div>`;
}

function Step({ step, index, mode }) {
  const [tone, label] = STATE[step.state] || STATE.unknown;
  const action = mode === "setup" && step.id === "tailscale" && step.state !== "done";
  return html`<${Row} tone=${tone} icon=${html`<${Icon} name=${ICONS[step.id] || "check"} size=${18} />`}
    title=${`${index + 1}. ${step.title}`} text=${step.summary}>
    <${Chip} tone=${tone}>${label}<//>
  <//>
  ${action && html`<${TailscaleLogin} />`}`;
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

export default function Setup({ mode = "panel" }) {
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
      <p class="muted small">${mode === "setup" ? "Режим налаштування: сторінка відкрита в домашній мережі, доки не підключено Tailscale. Решта кроків — у панелі."
        : s.ready ? "Усе налаштовано. Майстер лише показує стан і нічого не змінює."
        : "Кроки з позначкою «потрібно» ще не налаштовані. Дії кроків з'являтимуться тут."}</p>
      <div class="rows">${s.steps.map((step, i) => html`<${Step} key=${step.id + i} step=${step} index=${i} mode=${mode} />`)}</div>
    <//>
    ${mode !== "setup" && html`<${Sources} sources=${s.sources} />`}
  </div>`;
}
