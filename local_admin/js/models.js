// Моделі розпізнавання на пристрої (/api/models): чинна, бібліотека, стандартна з образу.
// Нова модель — одним архівом теки whisper-tiny (.zip з «Стиснути» у Finder чи з кнопки «Завантажити» іншої панелі).
import { html, useRef, useState } from "./lib.js";
import { request } from "./api.js";
import { refresh, useResource } from "./store.js";
import { ActionButton, ArmedButton, Chip, Row, note } from "./ui.js";
import { Icon } from "./icons.js";
import { size, stamp } from "./format.js";

const PATH = "/api/models";
export const modelName = m => (m.stock ? "стандартна whisper-tiny" : `whisper-tiny ${m.version || ""}`.trim());

// fetch з api.js обриває запит за 30 с, а архів у десятки МБ через Tailscale іде довше; тут — з прогресом.
function upload(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", PATH);
    xhr.upload.onprogress = e => e.lengthComputable && onProgress(Math.round(e.loaded / e.total * 100));
    xhr.onload = () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* не JSON */ }
      xhr.status < 300 ? resolve(body) : reject(new Error(typeof body.detail === "string" ? body.detail : `Не завантажено (HTTP ${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Зв’язок обірвався; перевірте список моделей перед повтором."));
    xhr.send(file);
  });
}

export function ModelLibrary({ hint = false }) {
  const res = useResource(PATH, 60000);
  const picker = useRef(null);
  const [progress, setProgress] = useState(null);
  const list = res.data.value?.models || [];
  const changed = text => { refresh(PATH); refresh("/api/setup"); note(text); };
  const add = async file => {
    if (!file) return;
    setProgress(0);
    try { const m = await upload(file, setProgress); changed(`Додано: ${modelName(m)}. Увімкніть її, коли буде зручно.`); }
    catch (error) { note(error.message); }
    finally { setProgress(null); picker.current.value = ""; }
  };
  return html`<div class="model-library">
    ${hint && html`<p class="small muted">Модель, навчена на вашому ефірі, лежить на старій Pi чи Mac: там у цьому ж списку
      натисніть «Завантажити», а тут — «Додати модель». Підійде й тека <code>whisper-tiny</code>, стиснута у Finder.</p>`}
    <div class="rows compact">
      ${res.error.value && html`<p class="muted small">Список недоступний. ${res.error.value.message}</p>`}
      ${list.map(m => html`<${Row} key=${m.id} tone=${m.active ? "ok" : ""} icon=${html`<${Icon} name="wave" size=${18} />`}
        title=${modelName(m)} text=${[size(m.bytes), m.id === "stock" ? "з образу" : m.added ? `від ${stamp(m.added)}` : ""].filter(Boolean).join(" · ")}>
        <div class="stat-row" style="align-items:center;gap:6px">
          <a class="link-button small" href=${`${PATH}/${m.id}/download`} download title="Архів для перенесення на інший пристрій">завантажити</a>
          ${!m.active && m.id !== "stock" && html`<${ArmedButton} class="ghost small-button" question="Видалити?"
            onConfirm=${async () => { await request(`${PATH}/${m.id}`, "DELETE"); changed(`Видалено: ${modelName(m)}.`); }}>Видалити<//>`}
          ${m.active ? html`<${Chip} tone="ok">увімкнена<//>`
            : html`<${ActionButton} class="ghost small-button" busyText="Перемикаю…"
              onClick=${async () => { await request(`${PATH}/${m.id}/activate`, "POST"); changed(`Увімкнено: ${modelName(m)}; розпізнавання перезапущено.`); }}>Увімкнути<//>`}
        </div>
      <//>`)}
    </div>
    <div class="stat-row" style="align-items:center">
      <input ref=${picker} type="file" accept=".zip,.tar,.tgz,.tar.gz,application/zip,application/gzip" hidden
        onChange=${e => add(e.currentTarget.files[0])} />
      <button type="button" class="ghost small-button" disabled=${progress !== null} onClick=${() => picker.current?.click()}>
        ${progress === null ? "Додати модель (архів .zip)…" : progress < 100 ? `Завантажую… ${progress}%` : "Перевіряю архів…"}</button>
    </div>
  </div>`;
}
