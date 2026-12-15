// «Дані → Резервні копії»: стан копій бази, створення нової, перелік.
import { html } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { JobButton, JobStatus, useServerJob } from "../jobs.js";
import { Chip, Panel, Pending, Row, StatTile } from "../ui.js";
import { Icon } from "../icons.js";
import { DriveConnect } from "../drive.js";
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
  const stale = !latest || age > STALE_H * 3600;
  return html`<div class="data-page">
    <article id="backups" class=${`panel backup-hero ${stale ? "warn" : "ok"}`}>
      <div class="hero-id">
        <span class="hero-mark"><${Icon} name="backup" size=${26} /></span>
        <div class="hero-title">
          <span class="eyebrow">Резервні копії бази</span>
          <h2>${latest ? `${ago(age)} тому` : "Копій ще немає"}</h2>
          <span class="muted small">${latest ? `остання ${stamp(latest.created)} · ${size(latest.size)}` : "перша з’явиться через 5 хв після старту приймача"}</span>
        </div>
        <span class="hero-tools"><${JobButton} id="backup-now" class="accent-button" task=${task}>Створити копію<//></span>
      </div>
      <${JobStatus} task=${task} done=${result && html`<p class="ok-text small">Копію створено: ${result}</p>`} />
      ${items !== undefined && html`<div class="stat-row tiles-3">
        <${StatTile} label="Копій" value=${num(list.length)} extra=${size(total)} />
        ${policy && html`<${StatTile} label="Авто" value=${`${policy.automatic_count} з ${policy.keep}`} extra=${storageSize(policy.automatic_bytes)}
          title="Найстаріші понад ліміт видаляються при створенні наступної копії" />
        <${StatTile} label="Інших" value=${num(policy.manual_count)} extra=${`${storageSize(policy.manual_bytes)} · не видаляються`} />`}
      </div>`}
    </article>
    <${Panel} id="gdrive" title=${html`<${Icon} name="backup" size=${18} />Google Drive`}>
      <${DriveConnect} />
    <//>
    ${items === undefined ? html`<${Pending} path="/api/backups" />` : list.length > 0 && html`<${Panel} title=${html`<${Icon} name="clock" size=${18} />Усі копії`}
      actions=${html`<span class="head-note">${list.length} · ${size(total)}</span>`}>
      <div class="rows compact backup-rows">
        ${list.map((b, i) => html`<${Row} key=${b.name} tone=${i === 0 ? "new" : ""} icon=${html`<${Icon} name="backup" size=${16} />`}
          title=${stamp(b.created)} text=${html`<code>${b.name}</code>`}>
          <span class="muted small">${ago(now() - b.created)} тому</span><${Chip} mono>${size(b.size)}<//>
          <a class="link-button small" href=${`/api/backups/${encodeURIComponent(b.name)}/download`} download
            title="Файл для перенесення на нову Pi: Налаштування → Система → База">завантажити</a>
        <//>`)}
      </div>
    <//>`}
  </div>`;
}
