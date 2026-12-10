// «Дані → Резервні копії»: стан копій бази, створення нової, перелік.
import { html } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { JobButton, JobStatus, useServerJob } from "../jobs.js";
import { Empty, Panel, StatTile } from "../ui.js";
import { ago, now, num, size, stamp, storageSize } from "../format.js";

const STALE_H = 30;   // остання копія старша — підсвічуємо

export default function Backups() {
  const items = useResource("/api/backups", 30000).data.value?.items;
  const policy = useResource("/api/storage", 60000).data.value?.backups;
  const task = useServerJob({ kind: "backup", start: () => request("/api/backups", "POST"),
    onDone: () => { refresh("/api/backups"); refresh("/api/storage"); } });
  const list = [...(items || [])].sort((a, b) => b.created - a.created);
  const latest = list[0], age = latest ? now() - latest.created : null;
  const total = list.reduce((sum, b) => sum + b.size, 0);
  const result = task.job?.status === "done" && task.job.result?.name;
  return html`<div class="data-page">
    <${Panel} id="backups" title="Резервні копії бази"
      actions=${html`<${JobButton} id="backup-now" class="" task=${task}>Створити копію<//>`}>
      <${JobStatus} task=${task} done=${result && html`<p class="ok-text small">Копію створено: ${result}</p>`} />
      ${items === undefined ? html`<p class="muted">Завантаження…</p>` : html`
        <div class="stat-row">
          <${StatTile} main label="Остання" value=${latest ? `${ago(age)} тому` : "немає"}
            tone=${!latest || age > STALE_H * 3600 ? "warn" : ""}
            extra=${latest ? stamp(latest.created) : "перша з’явиться через 5 хв після старту приймача"} />
          <${StatTile} label="Копій" value=${num(list.length)} extra=${size(total)} />
          <${StatTile} label="Розмір останньої" value=${latest ? size(latest.size) : "—"} />
        </div>
        ${policy && html`<p class="muted small policy">Автоматичних ${policy.automatic_count} з ${policy.keep} (${storageSize(policy.automatic_bytes)}):
          найстаріші понад ліміт видаляються при створенні наступної копії. Інші копії — ${policy.manual_count} (${storageSize(policy.manual_bytes)}) —
          автоматично не видаляються.</p>`}`}
    <//>
    ${list.length > 0 && html`<${Panel} title=${`Усі копії · ${list.length}`}>
      <ul class="file-list">
        ${list.map(b => html`<li key=${b.name}>
          <b>${stamp(b.created)}</b><span class="muted">${ago(now() - b.created)} тому</span>
          <span class="file-size">${size(b.size)}</span><code>${b.name}</code>
        </li>`)}
      </ul>
    <//>`}
    ${items !== undefined && !list.length && html`<${Empty}>Копій ще немає.<//>`}
  </div>`;
}
