// Довгі завдання належать серверу, а не відкритій вкладці: тут лише запуск і короткі запити стану.
// Можна закрити сторінку — завдання продовжиться; при поверненні стан підхоплюється з /api/jobs.
import { html, useEffect, useRef, useState } from "./lib.js";
import { request } from "./api.js";
import { note } from "./ui.js";

const STATES = { queued: "У черзі", running: "Виконую завдання", cancelled: "Скасовано", interrupted: "Перервано", failed: "Помилка" };
export const jobActive = job => ["queued", "running"].includes(job?.status);

// useServerJob({ kind: "backup", start: () => request("/api/backups", "POST"), onDone: result => … })
export function useServerJob({ kind, listType = null, start, onDone }) {
  const [job, setJob] = useState(null);
  const [error, setError] = useState(null);
  const generation = useRef(0), timer = useRef(0), finished = useRef(null);
  const done = useRef(onDone);
  done.current = onDone;
  function show(next, token) {
    if (token !== generation.current) return;
    setJob(next); setError(null);
    if (next.status === "done" && finished.current !== next.id) { finished.current = next.id; done.current?.(next.result, next); }
    if (jobActive(next)) timer.current = setTimeout(() => poll(next.id, token), 2500);
  }
  async function poll(id, token) {
    clearTimeout(timer.current);
    if (token !== generation.current) return;
    try { show(await request(`/api/jobs/${id}`), token); }
    catch (failure) {
      if (token !== generation.current) return;
      if ([401, 403, 404].includes(failure.status)) { setError(`${failure.message} Оновіть вхід або запустіть нову перевірку.`); return; }
      setError(`${failure.message} Відновлюю зв'язок; серверне завдання не скасовується.`);
      timer.current = setTimeout(() => poll(id, token), 2500);
    }
  }
  // Повернулися на сторінку — підхоплюємо останнє завдання цього виду.
  useEffect(() => {
    const token = ++generation.current;
    request("/api/jobs").then(jobs => {
      const found = jobs.items.find(j => j.kind === kind && (j.list_type || null) === listType);
      if (found) { finished.current = found.status === "done" ? found.id : null; poll(found.id, token); }
    }).catch(() => { /* вхід ще не завершено або сервер тимчасово недоступний */ });
    return () => { generation.current++; clearTimeout(timer.current); };
  }, [kind, listType]);
  async function run() {
    const token = ++generation.current;
    clearTimeout(timer.current);
    setJob({ status: "queued" }); setError(null);
    try { show(await start(), token); }
    catch (failure) { if (token === generation.current) { setJob(null); setError(failure.message); } }
  }
  async function cancel() {
    if (!job?.id) return;
    try { await request(`/api/jobs/${job.id}/cancel`, "POST"); await poll(job.id, generation.current); }
    catch (failure) { note(failure.message); }
  }
  return { job, error, run, cancel, active: jobActive(job) };
}

// Рядок стану завдання під кнопкою. done — що показати після успіху (результат малює сама сторінка).
export function JobStatus({ task, done = null, snapshotNote = false }) {
  const { job, error, active, cancel } = task;
  if (error) return html`<p class="bad-text small" role="status">${error}</p>`;
  if (!job) return null;
  if (job.status === "done") return html`<div role="status">
    ${job.finished && html`<p class="muted small">Збережений результат від ${new Date(job.finished * 1000).toLocaleString("uk-UA")}.
      ${snapshotNote ? " Перевірено знімок даних на час запуску; пізніші правки не враховані." : ""}</p>`}
    ${done}
  </div>`;
  const p = job.progress || {};
  const share = p.total ? ` · ${Math.min(100, Math.floor(100 * p.done / p.total))}% (${p.done} / ${p.total})` : "";
  const hint = job.error || (active ? "Можна закрити сторінку — завдання продовжиться, результат збережеться." : "Можна запустити повторно.");
  return html`<div role="status" class="job-status">
    <p class=${`small ${active ? "muted" : "warn-text"}`}>${STATES[job.status] || job.status}${share}. ${hint}</p>
    ${active && job.id && (job.status === "queued" || job.cancellable !== false)
      && html`<button type="button" class="ghost small-button" onClick=${cancel}>Скасувати завдання</button>`}
  </div>`;
}

// Кнопка запуску: під час завдання — «У черзі…» / «Виконується…».
export function JobButton({ task, class: cls = "ghost", children, ...rest }) {
  const label = task.active ? (task.job?.status === "queued" ? "У черзі…" : "Виконується…") : children;
  return html`<button type="button" ...${rest} class=${cls} disabled=${task.active} onClick=${task.run}>${label}</button>`;
}
