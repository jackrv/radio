// «Дані → Сховище»: ліміт аудіоархіву й автоматичне очищення, копії в Telegram, цілісність архіву, логи й диск.
import { html, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { JobButton, JobStatus, useServerJob } from "../jobs.js";
import { ActionButton, Chip, Panel, Row, StatTile, note } from "../ui.js";
import { Icon } from "../icons.js";
import { num, storageSize } from "../format.js";

const when = unix => new Date(unix * 1000).toLocaleString("uk-UA");

// Ліміт архіву однією смугою: що саме його займає і що видалиться першим.
const GROUPS = [
  ["protected", "Захищені", "розмічені й ті, що чекають розпізнавання"],
  ["radio", "Ефір", "нерозмічене, видаляється останнім"],
  ["speech", "Інше мовлення", "нерозмічене"],
  ["filtered", "Відсіяне", "тиша, закороткі, чорний список — видаляється першим"],
];
function Archive({ audio }) {
  if (!audio?.available) return html`<p class="muted">Аудіоархів ще не створено або його індекс недоступний.</p>`;
  const full = audio.bytes / audio.max_bytes, g = audio.unreviewed_by_group;
  const parts = { protected: [audio.protected_count, audio.protected_bytes], radio: [g?.radio.count, g?.radio.bytes],
    speech: [g?.speech.count, g?.speech.bytes], filtered: [g?.filtered.count, g?.filtered.bytes] };
  const scale = Math.max(audio.max_bytes, audio.bytes) || 1;
  const tone = audio.protected_bytes >= audio.max_bytes ? "bad" : full >= 0.9 ? "warn" : "";
  return html`
    <div class="capacity">
      <div class="capacity-head">
        <div><span class="eyebrow">Зайнято в ліміті WAV</span>
          <b class=${`capacity-value ${tone}`}>${(full * 100).toFixed(1)}%</b>
          <span class="muted">${storageSize(audio.bytes)} з ${storageSize(audio.max_bytes)} · вільно ${storageSize(audio.remaining_bytes)}</span></div>
      </div>
      <div class="capacity-bar" role="img" aria-label=${`Зайнято ${(full * 100).toFixed(1)}% ліміту`}>
        ${GROUPS.map(([key, label]) => {
          const share = (parts[key][1] || 0) / scale;
          return share > 0 && html`<i key=${key} class=${`cap-${key}`} style=${`width:${Math.max(share * 100, 0.6)}%`} title=${`${label}: ${storageSize(parts[key][1])}`}></i>`;
        })}
      </div>
      <ul class="capacity-legend">
        ${GROUPS.map(([key, label, hint]) => html`<li key=${key} title=${hint}><span class=${`swatch cap-${key}`}></span>
          <span>${label}</span><b>${num(parts[key][0] ?? 0)}</b><span class="muted">${storageSize(parts[key][1] ?? 0)}</span></li>`)}
        <li><span class="swatch cap-free"></span><span>Вільно</span><b></b><span class="muted">${storageSize(audio.remaining_bytes)}</span></li>
      </ul>
    </div>
    ${audio.protected_bytes >= audio.max_bytes && html`<p class="bad-text">Захищені записи вже займають увесь ліміт: нові нерозмічені можуть видалятися одразу. Розмітка не очищається автоматично.</p>`}
    ${audio.estimated_full_at && html`<p class="warn-text small">Ліміт може бути досягнутий близько ${when(audio.estimated_full_at)} за темпом останньої години. Це оцінка, не розклад.</p>`}
    <div class="stat-row tiles-4">
      <${StatTile} label="Очистити зараз" value=${num(audio.due_count)} tone=${audio.due_count ? "warn" : ""} extra=${storageSize(audio.due_bytes)} />
      <${StatTile} label="Нерозмічене живе" value=${`${audio.retention_days} дн`} extra=${`${num(audio.unreviewed_count)} · ${storageSize(audio.unreviewed_bytes)}`} />
      ${audio.low_rms_retention_seconds != null && html`<${StatTile} label="Тихі без розмітки" value=${`${Math.round(audio.low_rms_retention_seconds / 60)} хв`} extra="від запису" />`}
      <${StatTile} label="Найближча межа" value=${audio.next_age_expiry_at ? when(audio.next_age_expiry_at).slice(0, 10) : "—"}
        extra=${audio.next_age_expiry_at ? when(audio.next_age_expiry_at).slice(12) : "нерозмічених немає"} />
    </div>
    <details class="apron-details"><summary>Як працює очищення</summary>
      <p class="muted small">Очищення виконується після збереження нового аудіо та раз на хвилину за відсутності нових записів: за віком або обсягом — що настане раніше.
        Коли місця бракує, першим видаляється відсіяне програмою (тиша, закороткі, чорний список…), потім інше мовлення, ефір — останнім; у кожній групі спершу старіші.
        Розмічені й записи, що ще очікують розпізнавання, захищені та займають частину ліміту. Ліміт стосується WAV за індексом, не всього каталогу.
        Індекс SQLite з WAL/SHM займає ${storageSize(audio.metadata_bytes)} поза лімітом.</p>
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
  return html`<${Panel} id="telegram-retention" title=${html`<${Icon} name="telegram" size=${18} />Копії в Telegram`}>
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
  return html`<${Panel} id="archive-inventory" title=${html`<${Icon} name="check" size=${18} />Цілісність архіву`}>
    <p class="muted small">Чи для кожного запису індексу є WAV і навпаки. Лише перевірка — нічого не видаляє.</p>
    <${JobButton} task=${task}>Звірити WAV з індексом<//>
    <${JobStatus} task=${task} done=${r && html`<p class=${`small ${r.missing.length || r.orphans.length ? "warn-text" : "ok-text"}`}>
      Індекс: ${num(r.indexed)}; WAV: ${num(r.wav_files)}. Без WAV: ${r.missing.length}; без індексу старше години:
      ${r.orphans.length} · ${storageSize(r.orphan_bytes)}. Нічого не видалено.</p>`} />
  <//>`;
}

function Other({ s }) {
  const h = s.diagnostics;
  const row = (icon, title, text, value) => html`<${Row} icon=${html`<${Icon} name=${icon} size=${18} />`} title=${title} text=${text}>
    <${Chip} mono>${value}<//><//>`;
  return html`<${Panel} title=${html`<${Icon} name="disk" size=${18} />Диск, логи, діагностика`}>
    <div class="rows compact">
      ${row("disk", "Вільно на диску", "увесь диск, не ліміт архіву", storageSize(s.disk.free_bytes))}
      ${row("clock", "Історія діагностики", `${h.count} з ${h.max_sessions} сесій · до ${h.retention_days} днів`, `${storageSize(h.bytes)} / ${storageSize(h.max_bytes)}`)}
      ${s.logs.map(log => row("code", log.name, `активний ${storageSize(log.active_bytes)} з ${storageSize(log.max_file_bytes)} · архівів ${log.archive_count}/${log.max_archives}`, storageSize(log.bytes)))}
    </div>
    <details class="apron-details"><summary>Як ротуються логи</summary>
      <p class="muted small">Логи не мають строку в днях: ротація за розміром, до 5 архівів плюс активний файл для кожного журналу.
        Діагностика очищується під час запису знімка; будь-який ліміт може спрацювати раніше за інші.
        ${h.next_age_expiry_at ? `Найближча вікова межа діагностики — ${when(h.next_age_expiry_at)}. ` : ""}Перегляд нічого не очищає.</p>
    </details>
  <//>`;
}

export default function Storage() {
  const storage = useResource("/api/storage", 30000);
  const s = storage.data.value;
  return html`<div class="data-page">
    <${Panel} id="storage-status" class="storage-hero" title=${html`<${Icon} name="wave" size=${18} />Аудіоархів`}>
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
