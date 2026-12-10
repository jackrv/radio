// «Якість → Експерименти»: ліворуч черга тестів лабораторії (рецепти, вікна часу, керування), праворуч результати
// прогонів, звіт і порівняння двох. Тести не вмикають зміни в приймачі; під час тесту приймач лише записує фрагменти.
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { navigate } from "../router.js";
import { ActionButton, ArmedButton, note } from "../ui.js";
import { TimeInput } from "../timeline.js";
import { fix, num } from "../format.js";

const QUEUE = "/api/lab/queue", RUNS = "/api/experiments";
const WINDOWS_KEY = "radio345:lab-windows";
const pct = v => (v == null ? "—" : `${Math.round(v * 100)} %`);
const hm = t => new Date(t * 1000).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" });
const dateOf = t => { const d = new Date(t * 1000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const duration = m => (m >= 60 ? `${Math.floor(m / 60)} год ${m % 60} хв` : `${m} хв`);
const showIds = ids => navigate("recordings", { params: { kind: "all", q: ids.map(id => id.slice(0, 8)).join(",") } });

// Колонки: [ключ, назва, більше — краще, кількість (не частка)]. «Без правок» — частка фраз слово в слово.
const KEYS = [["no_edits", "Без правок", true], ["wer", "Помилка в словах", false], ["digits_exact", "Номери", true],
  ["recipient_accuracy_from_hypothesis", "Адресат", true], ["missed_speech", "Пропущено", false, true],
  ["false_text_on_non_speech", "Текст на старій мітці «Шум ефіру»", false, true], ["false_text_on_room_noise", "Хибний текст без мовлення", false, true],
  ["latency_p90_s", "Затримка p90, с", false, true]];
const value = (key, v, count) => (v == null ? "—" : count ? (key.includes("latency") ? fix(v, 1) : num(v)) : pct(v));
const withNoEdits = s => (s ? { ...s, no_edits: s.speech_records && s.exact_phrases != null ? s.exact_phrases / s.speech_records : null } : s);

function describe(run, presets) {
  const p = run.params || {}, preset = run.label.startsWith("q-") ? presets[run.label.slice(2)] : null;
  const parts = [
    { whisper: "лише Whisper, без обробки тексту", pipeline: "увесь шлях, як в ефірі", rules: "Whisper + правила", qwen: "Whisper + Qwen" }[p.variant] || p.variant || "",
    { receiver: "підказка як у приймачі", none: "без підказки", dictionary: "підказка: лише назви словника", phrases: "підказка: лише звороти",
      combined: "підказка: звороти + словник" }[p.prompt] || "",
    p.daily_codes === "latest" ? "+ останній код доби" : p.daily_codes === "append" ? "+ усі коди доби" : "",
    p.names_file ? "свій список назв" : "", p.retry === "on" ? "другий шанс" : "", p.model && String(p.model).includes("turbo") ? "модель turbo" : "",
    p.bandpass && p.bandpass !== "off" ? "фільтр частот" : "", p.resegment && p.resegment !== "none" ? "повторна нарізка" : "",
    Array.isArray(p.temperature) && p.temperature.length > 3 ? "широкі температури" : "", p.llm === "on" || p.llm === true ? "Qwen" : "",
    p.min_rms_gate ? `поріг гучності ${p.min_rms_gate}` : ""];
  return { title: preset?.title || run.label, details: parts.filter(Boolean).join(" · "), about: preset?.about || "" };
}

// ---------- Вікна часу: коли дозволено тести без розпізнавання ефіру ----------
// Рядки «дата · з — до» запам'ятовуються в браузері; план рахує сервер (той самий розрахунок, що й виконавець).
function windowTimes(list) {
  const out = [];
  let floor = Date.now() - 60000;
  for (const [from, to, day] of list) {
    if (!/^\d{2}:\d{2}$/.test(from) || !/^\d{2}:\d{2}$/.test(to) || from === to) return [];
    const start = day ? new Date(`${day}T${from}:00`) : (() => { const d = new Date(floor); const [h, m] = from.split(":").map(Number); d.setHours(h, m, 0, 0); return d; })();
    if (!Number.isFinite(start.getTime())) return [];
    if (!day) while (start.getTime() < floor) start.setDate(start.getDate() + 1);
    const end = new Date(start); const [eh, em] = to.split(":").map(Number); end.setHours(eh, em, 0, 0);
    if (end <= start) end.setDate(end.getDate() + 1);
    out.push([start.getTime() / 1000, end.getTime() / 1000]);
    floor = end.getTime();
  }
  return out;
}
function loadWindows() {
  let list;
  try { list = JSON.parse(localStorage.getItem(WINDOWS_KEY)); } catch (_) { list = null; }
  if (!Array.isArray(list) || !list.length) list = [["01:00", "02:55"], ["03:15", "06:55"]];
  const times = windowTimes(list.map(w => [w[0], w[1]]));
  return list.map((w, i) => [w[0], w[1], w[2] || (times[i] ? dateOf(times[i][0]) : dateOf(Date.now() / 1000))]);
}

function Windows({ presets, onStarted }) {
  const [list, setList] = useState(loadWindows);
  const [plan, setPlan] = useState(null);
  const seq = useRef(0);
  const save = next => { setList(next); try { localStorage.setItem(WINDOWS_KEY, JSON.stringify(next)); } catch (_) { /* сесія */ } };
  const key = JSON.stringify(list);
  useEffect(() => {
    const mine = ++seq.current, windows = windowTimes(list);
    if (!windows.length) { setPlan({ error: "Вкажіть дату й різний час початку та завершення." }); return undefined; }
    setPlan(null);
    const timer = setTimeout(() => request("/api/lab/plan", "POST", { windows })
      .then(r => { if (mine === seq.current) setPlan(r); }, e => { if (mine === seq.current) setPlan({ error: e.message }); }), 250);
    return () => clearTimeout(timer);
  }, [key]);
  const edit = (i, part, v) => save(list.map((w, j) => (j === i ? Object.assign([...w], { [part]: v }) : w)));
  const quick = hours => { const s = Math.ceil((Date.now() / 1000 + 60) / 300) * 300; save([[hm(s), hm(s + hours * 3600), dateOf(s)]]); };
  function add() {
    if (list.length >= 8) { note("Можна додати до 8 вікон."); return; }
    const w = windowTimes(list), s = w.length ? w[w.length - 1][1] : Date.now() / 1000 + 300;
    save([...list, [hm(s), hm(s + 7200), dateOf(s)]]);
  }
  async function go() {
    const windows = windowTimes(list), checked = await request("/api/lab/plan", "POST", { windows });
    if (!checked.plan.some(s => s.jobs.length)) { note("Вікна замалі: потрібно хоча б 10 хв."); return; }
    await request(`${QUEUE}/start`, "POST", { windows });
    note(`Заплановано: ${windows.map(w => `${hm(w[0])}–${hm(w[1])}`).join(", ")}. Поза вікнами приймач працює.`);
    onStarted();
  }
  const title = p => presets[p]?.title || p;
  return html`<details class="lab-windows" open>
    <summary>Запланувати на вікна часу</summary>
    <div class="lab-win-quick">${[1, 2, 4].map(h => html`<button type="button" key=${h} class="ghost small-button" onClick=${() => quick(h)}>Найближчі ${h} год</button>`)}
      <button type="button" class="ghost small-button" onClick=${add}>＋ вікно</button></div>
    ${list.map((w, i) => html`<div key=${i} class="lab-win-row">
      <input type="date" value=${w[2]} aria-label="Дата початку вікна" onInput=${e => edit(i, 2, e.currentTarget.value)} />
      <span class="muted small">з</span><${TimeInput} name="Початок вікна" value=${w[0]} onChange=${v => edit(i, 0, v)} />
      <span class="muted small">до</span><${TimeInput} name="Кінець вікна" value=${w[1]} onChange=${v => edit(i, 1, v)} />
      <button type="button" class="ghost lab-tool" title="Прибрати вікно" aria-label="Прибрати вікно" onClick=${() => save(list.filter((_, j) => j !== i))}>✕</button></div>`)}
    <div class="lab-plan">${!plan ? html`<p class="muted small">Сервер розраховує план…</p>` : plan.error ? html`<p class="bad-text small">${plan.error}</p>`
      : html`${plan.plan.map(slot => html`<div class="lab-plan-window"><b>${dateOf(slot.window[0]).slice(8, 10)}.${dateOf(slot.window[0]).slice(5, 7)} ${hm(slot.window[0])}–${hm(slot.window[1])}${dateOf(slot.window[1]) !== dateOf(slot.window[0]) ? " (+1 доба)" : ""}
          · ${Math.round((slot.window[1] - slot.window[0]) / 60)} хв</b>
          <span class=${slot.jobs.length ? "small" : "muted small"}>${slot.jobs.length ? slot.jobs.map(p => `${title(p.job.preset)} (≈${Math.round((p.end - p.start) / 60)} хв, до ${hm(p.end)}${p.partial ? ", далі пауза до наступного вікна" : ""})`).join(" → ")
            : "замале вікно — приймач працює"}</span></div>`)}
        ${plan.left?.length > 0 && html`<p class="warn-text small">Не завершиться в цих вікнах: ${plan.left.map(j => title(j.preset)).join(", ")} — стане на паузу, решту можна продовжити пізніше.</p>`}`}</div>
    <div class="lab-win-go"><${ActionButton} disabled=${!plan?.plan?.some(s => s.jobs.length)} onClick=${go}
      title="Лише у вікнах приймач записуватиме фрагменти без розпізнавання; потім доробить накопичене">Запланувати на ці вікна<//>
      <span class="muted small">Місцевий час. Наприкінці вікна тест стає на паузу й продовжується в наступному; поза вікнами — звичайне розпізнавання.</span></div>
  </details>`;
}

// ---------- Черга тестів ----------
const LAB_STATE = { starting: "запускається…", starting_capture: "вивантажую Whisper…", capturing_audio: "лише запис аудіофрагментів",
  restoring_recognition: "відновлюю Whisper…", running: "іде тест", cooldown: "пауза від перегріву", waiting: "чекає часу старту", idle: "не запущено" };
const ICON = { queued: "○", running: "◉", done: "✓", failed: "⚠", cancelled: "✕", paused: "⏸" };

function Queue({ q, reload }) {
  const presets = Object.fromEntries(q.presets.map(p => [p.key, p]));
  const runner = q.runner || {}, active = runner.active, jobs = q.jobs;
  const queued = jobs.filter(j => j.status === "queued"), running = jobs.find(j => j.status === "running");
  const estimate = preset => Math.round((q.estimates?.[preset] ?? (presets[preset]?.minutes || 30) * 60) / 60);
  const left = j => Math.max(1, Math.round(estimate(j.preset) * (j.remaining ?? 1)));
  const minutes = queued.reduce((a, j) => a + left(j), 0) + Math.max(0, queued.length - 1) * Math.round(q.cooldown_s / 60);
  const act = async (path, body, message) => { await request(path, "POST", body); await reload(); if (message) note(message); };
  const windowsText = (runner.windows || []).map(w => `${hm(w[0])}–${hm(w[1])}`).join(", ");
  const until = runner.until ? ` до ${hm(runner.until)}` : "";
  const banner = runner.capture_error ? `⚠ ${runner.capture_error}` : !active ? ""
    : runner.state === "waiting" ? `Черга чекає ${windowsText ? `вікон ${windowsText}` : `старту о ${hm(runner.start_at || runner.until)}`}. Приймач поки працює.`
    : runner.state === "cooldown" ? `Пауза між тестами${until}, щоб Mac охолов. Приймач слухає й записує фрагменти без розпізнавання.`
    : runner.state === "starting_capture" ? "Приймач слухає; чекаємо, поки Whisper вивантажиться перед тестом."
    : runner.state === "restoring_recognition" ? "Тести завершені; приймач завантажує Whisper і доробить накопичені фрагменти."
    : `Іде тест — приймач слухає й готує аудіофрагменти без розпізнавання. Очікують: ${num(q.capture?.pending_records || 0)}.`;
  const a = q.capture?.archive;
  const order = { base: 0, resegment: 1 };
  return html`<article class="panel lab-queue">
    <div class="panel-head"><h2>Черга тестів</h2><span class="head-note">${active ? LAB_STATE[runner.state] || runner.state
      : queued.length ? `у черзі ${queued.length} · ≈${duration(minutes)}` : "черга порожня"}</span></div>
    ${banner && html`<p class=${`lab-banner${runner.capture_error ? " bad" : ""}`}>${banner}</p>`}
    <div class="lab-jobs">${!jobs.length ? html`<p class="muted small">Тестів у черзі немає. Додайте рецепт нижче.</p>` : jobs.map(job => {
      const title = presets[job.preset]?.title || job.preset, p = job.progress;
      const done = p?.done ? `${num(p.done)}${p.total ? ` з ${num(p.total)}` : ""} записів` : "";
      const bits = [job.note, job.status === "running" && done, job.status === "done" && `готово о ${hm(job.finished)}`,
        job.status === "failed" && (job.error || `помилка (код ${job.returncode ?? "?"})`), job.status === "cancelled" && "скасовано", job.status === "paused" && "на паузі",
        !["running", "done"].includes(job.status) && done && (job.resumable || job.resume_dir) && `${done} готово`,
        job.status === "queued" && (job.resume_dir ? `продовження ≈${duration(left(job))}` : `≈${duration(estimate(job.preset))}`)].filter(Boolean);
      const position = queued.indexOf(job);
      return html`<div key=${job.id} class=${`lab-job ${job.status}`}>
        <span class="lab-job-icon">${ICON[job.status] || "•"}</span>
        <div class="lab-job-text"><b>${title}</b><span class="muted small">${bits.join(" · ")}</span>
          ${job.status === "running" && p?.total && html`<span class="q-track lab-progress"><i class="good" style=${{ width: `${Math.min(100, (p.done / p.total) * 100)}%` }}></i></span>`}</div>
        <span class="lab-job-tools">
          ${position > 0 && html`<${ActionButton} class="ghost lab-tool" title="Раніше" onClick=${() => act(`${QUEUE}/${job.id}/move`, { delta: -1 })}>↑<//>`}
          ${position >= 0 && position < queued.length - 1 && html`<${ActionButton} class="ghost lab-tool" title="Пізніше" onClick=${() => act(`${QUEUE}/${job.id}/move`, { delta: 1 })}>↓<//>`}
          ${job.status === "running" && html`<${ActionButton} class="ghost lab-tool" title="Пауза: зупинити тест і повернути розпізнавання; продовжити можна з того ж запису"
            onClick=${() => act(`${QUEUE}/${job.id}/pause`, undefined, "Тест на паузі — розпізнавання ефіру відновлюється.")}>⏸<//>`}
          ${job.resumable && html`<${ActionButton} class="ghost lab-tool" title="Продовжити зараз з того ж запису"
              onClick=${() => act(`${QUEUE}/${job.id}/resume`, { now: true }, "Тест продовжується з місця зупинки.")}>▶<//>
            <${ActionButton} class="ghost lab-tool" title="Повернути в чергу з того ж запису — за розкладом (вікна часу)"
              onClick=${() => act(`${QUEUE}/${job.id}/resume`, { now: false }, "Тест першим у черзі — оберіть вікна часу нижче.")}>⏲<//>`}
          ${["cancelled", "failed"].includes(job.status) && html`<${ActionButton} class="ghost lab-tool" title="Повторити з нуля: знову в чергу"
            onClick=${() => act(`${QUEUE}/${job.id}/retry`)}>↻<//>`}
          ${job.status === "running"
            ? html`<${ArmedButton} class="ghost lab-tool" question="Точно?" title="Зупинити цей тест (черга піде далі)" onConfirm=${async () => { await request(`${QUEUE}/${job.id}`, "DELETE"); await reload(); }}>✕<//>`
            : html`<${ActionButton} class="ghost lab-tool" title=${job.status === "queued" ? "Прибрати з черги" : "Прибрати з переліку"}
              onClick=${async () => { await request(`${QUEUE}/${job.id}`, "DELETE"); await reload(); }}>✕<//>`}
        </span></div>`; })}</div>
    <div class="lab-controls">
      ${!active && queued.length > 0 && html`<${ActionButton} title="Вивантажити Whisper, записувати фрагменти під час тестів, потім доробити їх"
        onClick=${() => act(`${QUEUE}/start`, {})}>▶ Почати зараз<//>`}
      ${active && running && html`<${ActionButton} onClick=${() => act(`${QUEUE}/${running.id}/pause`, undefined, "Тест на паузі — розпізнавання ефіру відновлюється.")}>⏸ Пауза<//>`}
      ${active && html`<${ActionButton} class="ghost" title="Дочекатися кінця тесту, що йде, і зупинити чергу" onClick=${() => act(`${QUEUE}/stop`, { now: false })}>Зупинити після поточного<//>
        <${ArmedButton} class="ghost danger-text" question="Перервати? Ще раз" onConfirm=${() => act(`${QUEUE}/stop`, { now: true })}>Зупинити зараз<//>`}
      ${jobs.some(j => j.status === "done") && html`<${ActionButton} class="link-button small" title="Прибрати успішно виконані (перервані лишаються)"
        onClick=${() => act(`${QUEUE}/clear`)}>Прибрати виконані<//>`}
    </div>
    ${!active && queued.length > 0 && html`<${Windows} presets=${presets} onStarted=${reload} />`}
    ${a && html`<details class="lab-capture"><summary class="small">Лише запис під час тестів: ${num(a.saved)} фрагментів · чекають ${num(a.pending)}</summary>
      <p class="small">${fix(a.audio_seconds / 60, 1)} хв аудіо; оброблено ${num(a.processed)}. Останній запис: ${a.last_recorded_at ? new Date(a.last_recorded_at * 1000).toLocaleString("uk-UA") : "ще немає"}.</p>
      ${q.capture.write_errors > 0 && html`<p class="bad-text small">Помилки запису аудіо за сесію приймача: ${num(q.capture.write_errors)}.</p>`}
      <button type="button" class="link-button small" onClick=${() => navigate("recordings", { params: { kind: "captured", period: "" } })}>Відкрити записи під час тестів</button></details>`}
    <details class="lab-presets"><summary>Додати тест · рецепти (${q.presets.length})</summary>
      <p class="muted small">Спершу базовий прогін, потім одна зміна. Рецепти не вмикають налаштувань у приймачі.</p>
      ${[...q.presets].sort((x, y) => (order[x.key] ?? 10) - (order[y.key] ?? 10)).map(p => html`<div key=${p.key} class="lab-preset" title=${p.about}>
        <div class="lab-preset-text"><b>${p.title}${p.key === "base" ? html` <span class="chip">базовий</span>` : ""}</b><span class="muted small">${p.about}</span></div>
        <span class="muted small nowrap">≈${duration(estimate(p.key))}</span>
        <${ActionButton} class="ghost small-button" title=${`На ${num(q.records)} розмічених записах; під час тесту приймач записуватиме фрагменти без розпізнавання`}
          onClick=${() => act(QUEUE, { preset: p.key }, `«${p.title}» — у черзі.`)}>＋ У чергу<//></div>`)}
    </details>
    <details class="lab-help"><summary class="muted small">Як це працює</summary><p class="muted small">Кожен тест проганяє всі розмічені записи архіву через розпізнавання
      з однією зміною й рахує, скільки фраз вийшло без правок, скільки слів і номерів почуто не так. Ефір і Telegram тести не зачіпають. Whisper large-v3 і приймач
      разом не вміщаються в пам’ять, тому на час тесту приймач слухає й лише записує фрагменти, а після — розпізнає накопичене. Між тестами — пауза від перегріву.</p></details>
  </article>`;
}

// ---------- Результати ----------
function Comparison({ r }) {
  if (!r.common) return html`<p class="bad-text small">Порівняння неможливе: немає спільного набору. Запустіть базовий і дослідний рецепти на тій самій розмітці.</p>`;
  const a = withNoEdits(r.a), b = withNoEdits(r.b);
  return html`<div class="lab-comparison">
    <p class="small">Спільних записів з однаковими еталонами: ${num(r.common)}. Виключено через зміну розмітки: ${num(r.excluded_reference || 0)};
      лише в базі ${num(r.only_a || 0)}, лише в тесті ${num(r.only_b || 0)}.</p>
    <table class="compact"><thead><tr><th>Показник</th><th class="num">База</th><th class="num">Тест</th><th class="num">Тест − база</th></tr></thead>
      <tbody>${KEYS.map(([key, title, higher, count]) => {
        const va = a[key], vb = b[key], d = va == null || vb == null ? null : vb - va;
        const text = d == null ? "—" : count ? `${d > 0 ? "+" : ""}${fix(d, key.includes("latency") ? 1 : 0)}` : `${d > 0 ? "+" : ""}${fix(d * 100, 1)} п.п.`;
        return html`<tr key=${key}><td>${title}</td><td class="num">${value(key, va, count)}</td><td class="num">${value(key, vb, count)}</td>
          <td class=${`num ${d && (higher ? d > 0 : d < 0) ? "ok-text" : d ? "bad-text" : ""}`}>${text}</td></tr>`; })}</tbody></table>
    <p class="small">За помилками слів: краще ${num(r.better || 0)}, гірше ${num(r.worse || 0)} фраз. Спершу «без правок», потім пропущене мовлення й хибний текст, далі WER.</p>
    ${((a.errors || 0) || (b.errors || 0)) > 0 && html`<p class="bad-text small">Помилки виконання: база ${a.errors || 0}, тест ${b.errors || 0}. Прогін з помилками потребує перевірки.</p>`}
    <div class="lab-examples">${(r.examples || []).map(ex => html`<button type="button" key=${ex.id} class="link-button small" onClick=${() => showIds([ex.id])}>
      ${ex.delta > 0 ? "Гірше" : "Краще"}: ${ex.id.slice(0, 8)} (${ex.delta > 0 ? "+" : ""}${ex.delta})</button>`)}</div>
  </div>`;
}

function Report({ result, presets }) {
  if (!result) return null;
  if (result.compare) return html`<section class="lab-result"><p class="muted small">База: ${result.a} · тест: ${result.b}</p><${Comparison} r=${result.compare} /></section>`;
  const run = result.run, s = run.summary || {}, info = describe(run, presets);
  return html`<section class="lab-result"><h3>${info.title}</h3><p class="muted small">${run.name} · ${info.details}</p>
    <p class="small">${run.complete ? "Завершено" : "Незавершено — частковий результат"}: ${run.done} / ${run.params?.records || "?"} записів · помилок виконання ${s.errors ?? "невідомо"}.
      Модель: ${run.params?.model || "не вказана"}.</p>
    <p class="small">Без правок: ${s.exact_phrases ?? "—"} / ${s.speech_records ?? "—"}; старий шум ефіру: ${s.false_text_on_non_speech ?? "—"} / ${s.non_speech_records ?? "—"};
      без мовлення: ${s.false_text_on_room_noise ?? "—"} / ${s.room_records ?? "—"}. «—» — даних немає, а не нуль.</p>
    ${s.literal_phrases !== undefined && html`<p class="muted small">Буквально однакові рядки: ${s.literal_phrases} / ${s.speech_records}. «Без правок» порівнює слова без регістру й пунктуації.</p>`}
    ${result.comparison ? html`<p class="muted small">База: ${result.baseline}</p><${Comparison} r=${result.comparison} />`
      : html`<p class="muted small">Для порівняння потрібні завершені базовий рецепт «Як зараз у приймачі» та цей тест. Результати не вмикають змін розпізнавання.</p>`}
  </section>`;
}

function Results({ presets, version }) {
  const r = useResource(RUNS, 60000).data.value;
  const [all, setAll] = useState(false);
  const [picked, setPicked] = useState([]);
  const [result, setResult] = useState(null);
  useEffect(() => { if (version) refresh(RUNS); }, [version]);   // змінився склад черги — нові прогони
  const runs = (r?.items || []).map(run => ({ ...run, summary: withNoEdits(run.summary) })).filter(run => all || run.complete);
  const toggle = name => setPicked(p => (p.includes(name) ? p.filter(x => x !== name) : [...p, name].slice(-2)));
  async function compare() {
    const [a, b] = picked;
    setResult({ a, b, compare: await request(`${RUNS}/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`) });
  }
  const report = async name => setResult(await request(`${RUNS}/${encodeURIComponent(name)}`));
  return html`<article class="panel lab-results">
    <div class="panel-head"><h2>Результати</h2><span class="lab-results-tools">
      <label class="small muted" title="Показати й перервані прогони"><input type="checkbox" checked=${all} onChange=${e => setAll(e.currentTarget.checked)} /> незавершені</label>
      <${ActionButton} class="ghost small-button" disabled=${picked.length !== 2} title="Позначте два прогони" onClick=${compare}>Порівняти вибрані<//></span></div>
    <${Report} result=${result} presets=${presets} />
    <div class="lab-runs"><table class="compact">
      <thead><tr><th></th><th>Коли</th><th>Тест</th><th class="num">Записів</th>${KEYS.map(([key, title]) => html`<th key=${key} class="num">${title}</th>`)}</tr></thead>
      <tbody>${!r ? html`<tr><td colspan="12" class="muted">Завантаження…</td></tr>` : !runs.length ? html`<tr><td colspan="12" class="muted">Завершених прогонів ще немає — додайте тест у чергу.</td></tr>`
        : runs.map(run => {
          const p = run.params || {}, info = describe(run, presets);
          const started = p.started_utc ? new Date(p.started_utc.replace(/^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)Z$/, "$1-$2-$3T$4:$5:$6Z")) : null;
          return html`<tr key=${run.name} class=${run.complete ? "" : "incomplete"}>
            <td><input type="checkbox" disabled=${!run.complete} checked=${picked.includes(run.name)} title="Позначити для порівняння" onChange=${() => toggle(run.name)} /></td>
            <td class="nowrap">${started ? started.toLocaleString("uk-UA", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—"}</td>
            <td class="lab-what" title=${info.about}><button type="button" class="link-button" onClick=${() => report(run.name)}>${info.title}</button>
              <span class="muted small">${info.details}</span></td>
            <td class="num">${run.complete ? num(run.done) : `${num(run.done)} / ${num(p.records || 0)}`}</td>
            ${KEYS.map(([key, , , count]) => html`<td key=${key} class="num">${value(key, run.summary?.[key], count)}</td>`)}</tr>`; })}</tbody>
    </table></div>
  </article>`;
}

export default function Experiments({ active }) {
  const [fast, setFast] = useState(false);
  const r = useResource(QUEUE, fast ? 3000 : 15000);
  const q = r.data.value;
  useEffect(() => { setFast(Boolean(q?.runner?.active)); }, [q?.runner?.active]);
  const fingerprint = q ? JSON.stringify(q.jobs.map(j => [j.id, j.status, j.run_dir])) : "";
  const presets = q ? Object.fromEntries(q.presets.map(p => [p.key, p])) : {};
  return html`<div class="lab-page">
    ${q ? html`<${Queue} q=${q} reload=${() => refresh(QUEUE)} />` : html`<article class="panel lab-queue"><p class="muted">Завантаження…</p></article>`}
    <${Results} presets=${presets} version=${fingerprint} />
  </div>`;
}
