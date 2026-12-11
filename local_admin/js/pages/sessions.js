// «Дані → Діагностика»: історія сесій приймача (затримки розпізнавання), лічильники й повний знімок.
import { html, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { ActionButton, Empty, Panel, StatTile } from "../ui.js";
import { Icon } from "../icons.js";
import { fix, num, stamp } from "../format.js";
import { LATENCY } from "../labels.js";

const HISTORY = "/api/diagnostics/history";

function download(snapshot) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(snapshot, null, 2)], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = `radio345-session-${snapshot.session}.json`;
  document.body.append(anchor); anchor.click(); anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Session({ id }) {
  const [snapshot, setSnapshot] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let stale = false;
    setSnapshot(null); setError(null);
    request(`${HISTORY}/${encodeURIComponent(id)}`).then(s => { if (!stale) setSnapshot(s); }, e => { if (!stale) setError(e.message); });
    return () => { stale = true; };
  }, [id]);
  if (error) return html`<p class="bad-text small">${error}</p>`;
  if (!snapshot) return html`<p class="muted small">Завантаження сесії…</p>`;
  const status = snapshot.session_status === "finished" ? "завершена (є фінальний знімок)" : "завершення не підтверджено";
  const metrics = Object.entries(LATENCY).map(([key, title]) => [title, snapshot.asr_latency?.ready?.[key]]).filter(([, m]) => m);
  const ready = snapshot.asr_latency?.ready || {}, sec = v => (v == null ? "—" : `${fix(v, 2)} с`);
  const total = ready.total_latency_s;
  return html`
    <div class="stat-row tiles-4 session-tiles">
      <${StatTile} main label="До готового тексту, p95" value=${sec(total?.recent_p95)} extra=${total ? `середня ${sec(total.mean)} · макс ${sec(total.max)}` : "ще не виміряно"}
        tone=${total?.recent_p95 > 15 ? "warn" : ""} />
      <${StatTile} label="Whisper, середня" value=${sec(ready.whisper_s?.mean)} extra=${ready.whisper_s ? `p95 ${sec(ready.whisper_s.recent_p95)}` : ""} />
      <${StatTile} label="Черга, p95" value=${sec(ready.queue_wait_s?.recent_p95)} extra=${ready.queue_wait_s ? `середня ${sec(ready.queue_wait_s.mean)}` : ""} />
      <${StatTile} label="Сегментів" value=${num(snapshot.counters?.["asr.measured_segments"] || 0)} extra=${snapshot.session_status === "finished" ? "сесія завершена" : "сесія триває?"} />
    </div>
    <p class="muted small">${stamp(snapshot.started_at)} · ${status} · останній знімок ${stamp(snapshot.updated_at)}</p>
    ${metrics.length ? html`<div class="table-wrap"><table class="compact metrics">
      <thead><tr><th>Метрика</th><th class="num">Середня</th><th class="num">p95 (128)</th><th class="num">Максимум</th><th class="num">Вимірювань</th></tr></thead>
      <tbody>${metrics.map(([title, m]) => html`<tr key=${title}><td>${title}</td><td class="num">${fix(m.mean, 3)}</td>
        <td class="num">${fix(m.recent_p95, 3)}</td><td class="num">${fix(m.max, 3)}</td><td class="num">${num(m.count)}</td></tr>`)}</tbody>
    </table></div>` : html`<${Empty}>У цій сесії ще немає вимірювань.<//>`}
    <div class="row-actions"><button type="button" class="ghost small-button" onClick=${() => download(snapshot)}>Завантажити JSON</button></div>
    <details><summary>Знімок сесії</summary><pre>${JSON.stringify(snapshot, null, 2)}</pre></details>`;
}

export default function Sessions() {
  const history = useResource(HISTORY, 30000).data.value;
  const overview = useResource("/api/overview", 10000).data.value;
  const [chosen, setChosen] = useState(null);
  const items = history?.items || [];
  const id = items.some(item => item.session === chosen) ? chosen : items[0]?.session;
  const counters = Object.entries(overview?.diagnostics?.counters || {}).sort(([a], [b]) => a.localeCompare(b));
  return html`<div class="data-page">
    <${Panel} title=${html`<${Icon} name="clock" size=${18} />Сесії приймача`} actions=${html`
      ${items.length > 0 && html`<select aria-label="Сесія" value=${id || ""} onChange=${e => setChosen(e.currentTarget.value)}>
        ${items.map(item => html`<option key=${item.session} value=${item.session}>${stamp(item.started_at)} · ${item.session.slice(0, 8)} ·
          ${item.session_status === "finished" ? "завершена" : "останній знімок"} · ${num(item.measured_segments)} сегм.</option>`)}
      </select>`}
      <${ActionButton} class="ghost small-button" onClick=${() => refresh(HISTORY)}>Оновити<//>`}>
      ${!history ? html`<p class="muted small">Завантаження…</p>`
        : id ? html`<${Session} key=${id} id=${id} />`
        : html`<${Empty}>Історія з’явиться після запуску оновленого приймача.<//>`}
      <details><summary>Пояснення й зберігання</summary>
        <p class="muted small">Часові метрики — у секундах, RTF — відношення часу до тривалості аудіо. Середні й максимуми — за сесію;
          p95 і докладні сегменти — останні 128. Знімок без позначки завершення не підтверджує, що процес досі працює.</p>
        ${history && html`<p class="muted small">До ${history.retention_days} днів, ${history.max_sessions} сесій та
          ${Math.round(history.max_bytes / 1048576)} МіБ. Оновлення приблизно кожні 30 с.</p>`}
      </details>
    <//>
    <${Panel} title=${html`<${Icon} name="code" size=${18} />Поточна сесія: лічильники`}>
      <details><summary>Усі лічильники · ${counters.length}</summary>
        <div class="table-wrap"><table class="compact">
          <tbody>${counters.map(([key, value]) => html`<tr key=${key}><td><code>${key}</code></td><td class="num">${num(value)}</td></tr>`)}</tbody>
        </table></div>
      </details>
      <details><summary>Повна діагностика (JSON)</summary><pre>${JSON.stringify(overview?.diagnostics || {}, null, 2)}</pre></details>
    <//>
  </div>`;
}
