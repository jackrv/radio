// Google Drive для копій бази (/api/gdrive): клієнт OAuth, вхід за кодом, вивантаження.
// Той самий блок — у «Дані → Резервні копії» і в кроці «База» майстра (там ще й список копій з Диска).
import { html, useState } from "./lib.js";
import { request } from "./api.js";
import { put, refresh, useResource } from "./store.js";
import { ActionButton, ArmedButton, Chip, Row, copyText, note } from "./ui.js";
import { Icon } from "./icons.js";
import { size, stamp } from "./format.js";

const PATH = "/api/gdrive";
const set = value => { put(PATH, value); return value; };

function ClientForm() {
  const [id, setId] = useState(""), [secret, setSecret] = useState("");
  return html`<div class="drive-client">
    <p class="small muted">Один раз для всіх ваших пристроїв: у <a href="https://console.cloud.google.com/" target="_blank" rel="noopener">Google Cloud</a>${" "}
      увімкніть Google Drive API, створіть OAuth-клієнт типу <b>«TVs and Limited Input devices»</b>${" "}
      і опублікуйте застосунок («Аудиторія → Опублікувати»), інакше вхід злітає за 7 днів.</p>
    <div class="stat-row" style="align-items:center;gap:6px">
      <input type="text" style="flex:1;min-width:0" autocomplete="off" spellcheck="false" placeholder="ID клієнта (…apps.googleusercontent.com)" value=${id} onInput=${e => setId(e.currentTarget.value)} />
      <input type="password" style="flex:1;min-width:0" autocomplete="off" placeholder="Секрет клієнта" value=${secret} onInput=${e => setSecret(e.currentTarget.value)} />
      <${ActionButton} class="ghost small-button" busyText="Зберігаю…" disabled=${!id || !secret}
        onClick=${async () => set(await request(`${PATH}/client`, "PUT", { id, secret }))}>Зберегти<//>
    </div>
  </div>`;
}

export function DriveConnect({ upload = true }) {
  const res = useResource(PATH, 5000);
  const s = res.data.value;
  if (!s) return html`<p class="muted small">${res.error.value ? res.error.value.message : "Завантаження…"}</p>`;
  if (!s.client) return html`<${ClientForm} />`;
  if (s.code) return html`<div class="drive-code">
    <div class="stat-row" style="align-items:center;gap:10px">
      <code class="drive-user-code">${s.code.user_code}</code>
      <a class="button" href=${s.code.url} target="_blank" rel="noopener"
        onClick=${() => copyText(s.code.user_code).then(() => note("Код скопійовано: вставте його на сторінці Google."), () => {})}>Скопіювати й відкрити Google</a>
    </div>
    <p class="small muted">Вставте код і дозвольте доступ — далі сторінка продовжить сама.</p>
  </div>`;
  if (!s.connected) return html`<div class="stat-row" style="align-items:center;gap:6px">
    <${ActionButton} class=${upload ? "" : "ghost small-button"} busyText="Прошу код…" onClick=${async () => set(await request(`${PATH}/login`, "POST"))}>Увійти в Google Drive<//>
    ${upload && html`<${ArmedButton} class="link-button" question="Інший клієнт?" onConfirm=${() => set({ ...s, client: false })}>інший клієнт<//>`}
  </div>`;
  const last = s.last_upload, failed = s.last_error && (!last || s.last_error.at > last.at);
  return html`<${Row} tone=${failed ? "warn" : "ok"} icon=${html`<${Icon} name="backup" size=${18} />`} title="Google Drive підключено"
    text=${failed ? `Помилка ${stamp(s.last_error.at)}: ${s.last_error.text}`
      : last ? `Остання на Диску: ${stamp(last.at)} · щоденні копії вивантажуються самі` : "Щоденні копії вивантажуватимуться самі"}>
    <div class="stat-row" style="align-items:center;gap:6px">
      ${upload && html`<${ActionButton} class="ghost small-button" disabled=${s.uploading} busyText="Починаю…"
        onClick=${async () => { set(await request(`${PATH}/upload`, "POST")); note("Вивантаження почалося; результат з'явиться тут."); }}>
        ${s.uploading ? "Вивантажую…" : "Вивантажити зараз"}<//>`}
      <${ArmedButton} class="link-button" question="Відключити Диск?" onConfirm=${async () => set(await request(PATH, "DELETE"))}>відключити<//>
    </div>
  <//>`;
}

// Майстер: копії з Диска цієї ж «Radio 345» — перенести на свіжу Pi.
export function DriveBackups({ onImported }) {
  const s = useResource(PATH, 5000).data.value;
  const list = useResource(s?.connected ? `${PATH}/backups` : null, 60000);
  const items = list.data.value?.items;
  if (!s?.connected) return null;
  if (list.error.value) return html`<p class="small muted">Список з Диска недоступний. ${list.error.value.message}</p>`;
  if (!items) return html`<p class="small muted">Читаю Диск…</p>`;
  if (!items.length) return html`<p class="small muted">На Диску в теці «Radio 345» копій немає: вивантажте її на старій Pi
    («Дані → Резервні копії → Вивантажити зараз»).</p>`;
  return html`<div class="rows compact">${items.slice(0, 5).map(f => html`<${Row} key=${f.id} icon=${html`<${Icon} name="backup" size=${16} />`}
    title=${stamp(Date.parse(f.created) / 1000)} text=${html`<code>${f.name}</code>`}>
    <${Chip} mono>${size(f.size)}<//>
    <${ArmedButton} class="ghost small-button" question="Замінити базу? Ще раз" busyText="Переношу…"
      onConfirm=${async () => {
        const response = await fetch(`/api/setup/database/drive/${encodeURIComponent(f.id)}`, { method: "POST", credentials: "same-origin" });
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`);
        onImported(body); refresh(PATH);
      }}>Перенести<//>
  <//>`)}</div>`;
}
