// «Служби → Telegram»: стан відправки, черга правок старих повідомлень і автовидалення копій — усе на одній вкладці.
import { html, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { ActionButton, ArmedButton, Chip, Pending, StatTile, note } from "../ui.js";
import { Icon } from "../icons.js";
import { now, num } from "../format.js";

// Автовидалення копій фраз у Telegram: нова година діє за кілька секунд.
function Retention() {
  const settings = useResource("/api/runtime-settings", 60000).data.value;
  const saved = settings?.values?.TELEGRAM_AUTO_DELETE_HOURS ?? 0;
  const [hours, setHours] = useState(null);
  useEffect(() => setHours(null), [saved]);
  const value = hours ?? String(saved);
  const changed = settings && Number(value) !== Number(saved);
  async function save() {
    await request("/api/runtime-settings", "PUT", { values: { TELEGRAM_AUTO_DELETE_HOURS: Number(value) }, expected_revision: settings.revision });
    await refresh("/api/runtime-settings");
    note("Строк збереження копій у Telegram оновлено.");
  }
  return html`<div class="inline-field tg-retention" id="telegram-retention">
    <label for="telegram-hours">Видаляти копії фраз через</label>
    <input id="telegram-hours" type="number" min="0" max="47" inputmode="numeric" value=${value} disabled=${!settings}
      onInput=${e => setHours(e.currentTarget.value)} />
    <span class="muted">год</span>
    ${changed && html`<${ActionButton} busyText="Зберігаю…" onClick=${save}>Зберегти<//>`}
    <span class="muted small">0 — вимкнено; 1–47 — лише копії з відомим часом доставки. Аудіоархів і навчання не видаляються.</span>
  </div>`;
}

export default function Telegram() {
  const data = useResource("/api/overview", 10000).data.value;
  if (!data) return html`<${Pending} path="/api/overview" />`;
  const d = data.diagnostics || {}, c = d.counters || {}, g = d.gauges || {}, t = data.telegram_sync || {};
  const fresh = d.updated_at && now() - d.updated_at < 120;
  const [state, tone] = !fresh ? ["немає свіжих даних", "warn"] : g["workers.telegram_alive"] === false ? ["потік зупинено", "bad"] : ["працює", "ok"];
  const pollFailures = Object.entries(c).filter(([k]) => k.startsWith("telegram.getUpdates.") && !k.endsWith("attempts") && !k.endsWith("http_200"))
    .reduce((sum, [, v]) => sum + v, 0);
  const blocked = c["telegram.recipient_blocked"] || 0;
  async function sync(mode) {
    const result = await request(`/api/telegram-sync/${mode}`, "POST");
    note(mode === "retry" ? `Повернуто в чергу: ${result.count}. Приймач оновить повідомлення у фоні.` : `Пропущено: ${result.count}. Текст у базі збережено.`);
    await refresh("/api/overview");
  }
  return html`<article class="panel tg-page" id="telegram">
    <div class="panel-head"><h2><${Icon} name="telegram" size=${18} />Telegram</h2>
      <span class="head-note">Відправка голосових і виправлень: <${Chip} tone=${tone}>${state}<//></span></div>
    <div class="stat-row tiles-3">
      <${StatTile} main label="Голосових за сесію" value=${num(c["telegram.sendVoice.api_confirmed"] || 0)} />
      <${StatTile} label="Правки в черзі" value=${num(t.pending)} extra="оновлення старих повідомлень" />
      <${StatTile} label="Не вдалося" value=${num(t.exhausted)} extra="після 8 спроб" tone=${t.exhausted ? "bad" : ""} />
    </div>
    <div class="facts">
      <span class=${pollFailures ? "bad-text" : ""}>Збоїв опитування бота: <b>${num(pollFailures)}</b></span>
      <span class=${blocked ? "bad-text" : ""}>Заблокували бота: <b>${num(blocked)}</b></span>
      <span>Копій повідомлень: <b>${num(t.copies)}</b></span>
      <span>Службових повідомлень: <b>${num(c["telegram.alert_sent"] || 0)}</b></span>
    </div>
    ${t.exhausted > 0 && html`<div class="tg-failed">
      <span class="small">Вичерпано 8 спроб оновити виправлений текст у старих повідомленнях; правки в базі збережені.</span>
      <${ActionButton} class="ghost small-button" onClick=${() => sync("retry")}>Повторити<//>
      <${ArmedButton} class="ghost small-button" question="Пропустити? Ще раз" onConfirm=${() => sync("skip")}>Пропустити<//>
    </div>`}
    ${t.skipped > 0 && html`<p class="muted small">Пропущено за вашим рішенням: ${t.skipped} оновлень старих копій. Нова правка знову стане в чергу.</p>`}
    <${Retention} />
  </article>`;
}
