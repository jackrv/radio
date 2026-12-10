// «Дані → Сховище»: ліміт аудіоархіву й автоматичне очищення, копії в Telegram, цілісність архіву, логи й диск.
import { html, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { JobButton, JobStatus, useServerJob } from "../jobs.js";
import { ActionButton, KV, Panel, StatTile, note } from "../ui.js";
import { num, storageSize } from "../format.js";

const when = unix => new Date(unix * 1000).toLocaleString("uk-UA");

function Archive({ audio }) {
  if (!audio?.available) return html`<p class="muted">Аудіоархів ще не створено або його індекс недоступний.</p>`;
  const full = audio.bytes / audio.max_bytes, g = audio.unreviewed_by_group;
  return html`
    <div class="stat-row">
      <${StatTile} main label="WAV у ліміті" value=${`${(full * 100).toFixed(1)}%`} tone=${full >= 0.9 ? "warn" : ""} bar=${Math.min(1, full)}
        extra=${`${storageSize(audio.bytes)} з ${storageSize(audio.max_bytes)}`} />
      <${StatTile} label="До ліміту" value=${storageSize(audio.remaining_bytes)} />
      <${StatTile} label="Очистити зараз" value=${num(audio.due_count)} tone=${audio.due_count ? "warn" : ""} extra=${storageSize(audio.due_bytes)} />
      <${StatTile} label="Захищені" value=${num(audio.protected_count)} extra=${storageSize(audio.protected_bytes)}
        title="Розмічені й ті, що ще очікують розпізнавання: автоматично не видаляються" />
    </div>
    ${audio.protected_bytes >= audio.max_bytes && html`<p class="bad-text">Захищені записи вже займають увесь ліміт: нові нерозмічені можуть видалятися одразу. Розмітка не очищається автоматично.</p>`}
    ${audio.estimated_full_at && html`<p class="warn-text small">Ліміт може бути досягнутий близько ${when(audio.estimated_full_at)} за темпом останньої години. Це оцінка, не розклад.</p>`}
    <div class="kv-columns">
      <${KV} rows=${[
        ["Без захисту", `${num(audio.unreviewed_count)} · ${storageSize(audio.unreviewed_bytes)} · до ${audio.retention_days} днів`],
        ["Найближча межа за віком", audio.next_age_expiry_at ? when(audio.next_age_expiry_at) : "нерозмічених немає"],
        audio.low_rms_retention_seconds != null && ["Тихі записи без розмітки", `до ${Math.round(audio.low_rms_retention_seconds / 60)} хв від запису`],
        ["Індекс SQLite та WAL/SHM", storageSize(audio.metadata_bytes)],
      ]} />
      ${g && html`<${KV} rows=${[
        ["Нерозмічені: ефір", `${num(g.radio.count)} · ${storageSize(g.radio.bytes)}`],
        ["Нерозмічені: інше мовлення", `${num(g.speech.count)} · ${storageSize(g.speech.bytes)}`],
        ["Нерозмічені: відсіяне програмою", `${num(g.filtered.count)} · ${storageSize(g.filtered.bytes)}`],
      ]} />`}
    </div>
    <details><summary>Як працює очищення</summary>
      <p class="muted small">Очищення виконується після збереження нового аудіо та раз на хвилину за відсутності нових записів: за віком або обсягом — що настане раніше.
        Коли місця бракує, першим видаляється відсіяне програмою (тиша, закороткі, чорний список…), потім інше мовлення, ефір — останнім; у кожній групі спершу старіші.
        Розмічені й записи, що ще очікують розпізнавання, захищені та займають частину ліміту. Ліміт стосується WAV за індексом, не всього каталогу.</p>
    </details>`;
}

// Автовидалення копій фраз у Telegram: година налаштування набуває чинності за кілька секунд.
function TelegramRetention() {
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
  return html`<${Panel} id="telegram-retention" title="Автоочищення копій у Telegram" class="sys">
    <div class="inline-field">
      <label for="telegram-hours">Видаляти копії фраз через</label>
      <input id="telegram-hours" type="number" min="0" max="47" inputmode="numeric" value=${value} disabled=${!settings}
        onInput=${e => setHours(e.currentTarget.value)} />
      <span class="muted">год</span>
      ${changed && html`<${ActionButton} busyText="Зберігаю…" onClick=${save}>Зберегти<//>`}
    </div>
    <p class="muted small">0 — вимкнено; 1–47 — увімкнено. Лише копії з відомим часом доставки. Аудіоархів і навчання не видаляються.</p>
  <//>`;
}

function Inventory() {
  const task = useServerJob({ kind: "archive_inventory", start: () => request("/api/archive-inventory", "POST") });
  const r = task.job?.status === "done" ? task.job.result : null;
  return html`<${Panel} id="archive-inventory" title="Цілісність аудіоархіву" class="sys">
    <p class="muted small">Чи для кожного запису індексу є WAV і навпаки. Лише перевірка — нічого не видаляє.</p>
    <${JobButton} task=${task}>Звірити WAV з індексом<//>
    <${JobStatus} task=${task} done=${r && html`<p class=${`small ${r.missing.length || r.orphans.length ? "warn-text" : "ok-text"}`}>
      Індекс: ${num(r.indexed)}; WAV: ${num(r.wav_files)}. Без WAV: ${r.missing.length}; без індексу старше години:
      ${r.orphans.length} · ${storageSize(r.orphan_bytes)}. Нічого не видалено.</p>`} />
  <//>`;
}

function Other({ s }) {
  const h = s.diagnostics;
  return html`<${Panel} title="Логи, діагностика й диск" class="sys">
    <${KV} rows=${[
      ["Вільно на диску", storageSize(s.disk.free_bytes)],
      ["Історія діагностики", `${h.count}/${h.max_sessions} сесій · ${storageSize(h.bytes)} / ${storageSize(h.max_bytes)} · до ${h.retention_days} днів`],
      h.next_age_expiry_at && ["Найближча вікова межа діагностики", when(h.next_age_expiry_at)],
      ...s.logs.map(log => [log.name, `${storageSize(log.bytes)} · активний ${storageSize(log.active_bytes)} / ${storageSize(log.max_file_bytes)} · архівів ${log.archive_count}/${log.max_archives}`]),
    ]} />
    <details><summary>Як ротуються логи</summary>
      <p class="muted small">Логи не мають строку в днях: ротація за розміром, до 5 архівів плюс активний файл для кожного журналу.
        Діагностика очищується під час запису знімка; будь-який ліміт може спрацювати раніше за інші. «Вільно на диску» — не вільне місце в ліміті архіву.
        Перегляд нічого не очищає.</p>
    </details>
  <//>`;
}

export default function Storage() {
  const storage = useResource("/api/storage", 30000);
  const s = storage.data.value;
  return html`<div class="data-page">
    <${Panel} id="storage-status" title="Аудіоархів і автоматичне очищення">
      ${s ? html`<${Archive} audio=${s.audio} />`
        : storage.error.value ? html`<p class="muted">Дані сховища недоступні. ${storage.error.value.message}</p>`
        : html`<p class="muted">Завантаження…</p>`}
    <//>
    <div class="sys-grid data-grid">
      <${TelegramRetention} />
      <${Inventory} />
      ${s && html`<${Other} s=${s} />`}
    </div>
  </div>`;
}
