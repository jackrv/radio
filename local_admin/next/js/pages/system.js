// «Служби → Стан»: пристрій, на якому працює панель (Pi), його служби й звук, оновлення, моделі й Telegram.
// Сценарій «дві машини» (режими Pi/Mac, переїзд дому, картка Mac) прибрано 10.12.2026: усе працює на Pi.
// Дані оновлюються за таймером, але картки не перебудовуються: розкриті блоки, вибір звуку
// й кнопки «натисніть ще раз» лишаються як були.
import { html, signal, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { put, refresh, resource, useResource } from "../store.js";
import { navigate } from "../router.js";
import { ActionButton, ArmedButton, Chip, Dot, Meter, Panel, Row, StatTile, note } from "../ui.js";
import { Icon } from "../icons.js";
import { ago, fix, now, num, sleep, stamp, storageSize } from "../format.js";

const DEVICES = "/api/devices";
const PROCESS_NAMES = { node: "Ефір", asr: "Розпізнавання й бот", panel: "Панель", api: "API Mini App", tunnel: "Тунель Mini App", worker: "Whisper" };
const CONTROLLED = { mac: ["worker", "node", "asr", "api", "tunnel"], pi: ["node", "asr", "panel", "api", "tunnel"] };
const VERB_TEXT = { start: "Запустити", stop: "Зупинити", restart: "Перезапустити" };
const VERB_ICON = { start: "▶", stop: "■", restart: "↻" };
const PENDING_TEXT = { start: "запускається…", stop: "зупиняється…", restart: "перезапускається…" };
const UPDATE_PHASE = { copying: "беру з GitHub", updating: "Pi бере код з GitHub", checking: "перевіряю", restarting: "перезапускаю служби" };
const SYSTEM_PHASE = { checking: "перевіряю оновлення…", upgrading: "оновлюю систему, кілька хвилин…" };
const SERVICE_MODE = { r345: "r345", systemd: "systemd (Pi)", none: "запущено окремо" };
const SERVICE_WAIT_S = 40;
const deviceTitle = name => (name === "pi" ? "Pi" : "Mac");
const short = value => (value || "—").slice(0, 7);
const shortModel = name => (name || "—").replace(/^mlx-community\//, "").replace(/-mlx$/, "");

// Команда службі видима від натискання до підтвердженого результату, а не до відповіді на запит.
const pending = signal({});

// true — виконано, false — не вийшло, null — ще триває.
function serviceDone(p, verb, pid) {
  if (!p) return null;
  if (verb === "stop") return p.alive ? null : true;
  if (p.blocked && !p.alive) return false;
  if (!p.alive) return null;
  return verb === "restart" && pid && p.pid ? (p.pid !== pid ? true : null) : true;
}

async function runService(name, process, verb) {
  const key = `${name}/${process}`;
  if (pending.peek()[key]) return null;
  const devices = await refresh(DEVICES).catch(() => null);
  const pid = devices?.[name]?.processes?.[process]?.pid;
  pending.value = { ...pending.peek(), [key]: verb };
  let done = null;
  try {
    const deadline = Date.now() + SERVICE_WAIT_S * 1000;
    // Власна панель, перезапускаючись, обриває відповідь: результат видно зі стану.
    try { await request(`/api/devices/${name}/${process}/${verb}`, "POST"); }
    catch (error) { if (process !== "panel" || error.status) throw error; }
    while (done === null && Date.now() < deadline) {
      await sleep(1000);
      let fresh;
      try { fresh = await request(`${DEVICES}?fresh=true`); } catch (_) { continue; }
      put(DEVICES, fresh);
      done = serviceDone(fresh[name]?.processes?.[process], verb, pid);
    }
  } finally {
    const { [key]: _, ...rest } = pending.peek();
    pending.value = rest;
  }
  const title = `${PROCESS_NAMES[process]} на ${deviceTitle(name)}`;
  note(done ? `${title}: ${verb === "stop" ? "зупинено" : "працює"}.`
    : `${title}: ${done === false ? "не запустилося" : "результат не підтверджено"}, перевірте стан.`);
  return done;
}


function serviceNeed(process, p) {
  if (p.blocked && !p.alive) return "зайнято іншим процесом";
  if (process === "tunnel") return p.alive ? "працює" : "за потреби";
  return p.alive ? "працює" : "зупинено";
}

// ---------- Пристрій і служби ----------
const PROCESS_HINT = { node: "прийом і передача звуку", asr: "Whisper, текст, Telegram-бот", panel: "ця сторінка",
  api: "дані для Mini App", tunnel: "публічна адреса Mini App", worker: "модель розпізнавання" };
// Головні служби: без них прийом не працює повністю.
const CORE = ["node", "asr", "api"];
const MODEL_STATE = { ready: "готова", loading: "завантажується", waiting: "чекає модель", paused: "віддано лабораторії", disabled: "вимкнено" };
const modelState = model => { const state = typeof model === "object" && model ? model.state : model; return state ? MODEL_STATE[state] || state : ""; };

function ServiceRow({ name, process, p, d, canControl }) {
  const waiting = pending.value[`${name}/${process}`];
  const state = waiting ? PENDING_TEXT[waiting] : serviceNeed(process, p);
  const tone = waiting ? "busy" : p.alive ? "ok" : process === "tunnel" ? "" : "bad";
  const verbs = !canControl ? [] : p.alive ? (d.self === "pi" && process === "panel" ? ["restart"] : ["restart", "stop"]) : ["start"];
  const run = verb => runService(name, process, verb).catch(error => note(error.message));
  return html`<${Row} tone=${tone} class="svc" icon=${html`<${Icon} name=${process} size=${18} />`} title=${PROCESS_NAMES[process] || process} text=${PROCESS_HINT[process]}>
    <${Chip} tone=${tone === "busy" ? "new" : tone}>${state}<//>
    ${verbs.length > 0 && html`<span class="seg">${verbs.map(verb => {
      const label = `${VERB_TEXT[verb]}: ${PROCESS_NAMES[process]}`;
      const title = VERB_TEXT[verb] + (d.self === "pi" && verb === "stop" ? " (до перезавантаження Pi)" : "");
      const props = { key: verb, class: verb === "stop" ? "danger-seg" : "", title, "aria-label": label, disabled: Boolean(waiting) };
      // Запуск і перезапуск — одразу; зупинка й відкриття публічної адреси — другим натисканням.
      if (verb === "stop") return html`<${ArmedButton} ...${props} question="Точно?" onConfirm=${() => run(verb)}>${VERB_ICON[verb]}<//>`;
      if (process === "tunnel") return html`<${ArmedButton} ...${props} question="Відкрити?" onConfirm=${() => run(verb)}>${VERB_ICON[verb]}<//>`;
      return html`<button type="button" ...${props} onClick=${() => run(verb)}>${VERB_ICON[verb]}</button>`;
    })}</span>`}
  <//>`;
}

// Верх сторінки: який пристрій, чи все працює, і три головні показники.
function DeviceHero({ name, device, session, actions }) {
  const processes = Object.entries(device.processes || {});
  const on = processes.filter(([, p]) => p.alive).length;
  const busy = CORE.some(n => pending.value[`${name}/${n}`]);
  const missing = CORE.some(n => device.processes?.[n] && !device.processes[n].alive);
  const tone = !device.reachable ? "bad" : busy ? "warn" : missing ? "warn" : "ok";
  const status = !device.reachable ? "недоступний" : busy ? "зміна стану…" : missing ? "не все працює" : "усе працює";
  const temp = device.temp_c;
  return html`<article id="devices" class=${`panel device-hero ${tone}`}>
    <div class="hero-id">
      <span class="hero-mark"><${Icon} name="system" size=${26} /></span>
      <div class="hero-title">
        <span class="eyebrow">Пристрій</span>
        <h2>${deviceTitle(name)} <span class=${`hero-status ${tone}`}><${Dot} tone=${tone} />${status}</span></h2>
        <span class="muted small">${device.reachable
          ? `${on} з ${processes.length} служб · подій ${device.events == null ? "—" : num(device.events)} · остання ${device.last_event ? ago(now() - device.last_event) : "—"}${device.queue ? ` · у черзі ${num(device.queue)}` : ""}`
          : device.error || ""}</span>
      </div>
      <span class="hero-tools">${actions}</span>
    </div>
    ${device.reachable && html`<div class="hero-meters">
      ${temp != null && html`<${Meter} label="Температура" text=${`${fix(temp, 1)} °C`} share=${temp / 85}
        tone=${temp >= 80 ? "bad" : temp >= 70 ? "warn" : ""} title="Шкала до 85 °C: вище Pi сама знижує частоту" />`}
      <div class="meter"><div class="meter-head"><span class="eyebrow">Вільно на диску</span><b>${storageSize(device.disk_free)}</b></div></div>
      <div class="meter"><div class="meter-head"><span class="eyebrow">Сесія приймача</span><b>${session ? ago(now() - session) : "—"}</b></div></div>
      ${modelState(device.model) && html`<div class="meter"><div class="meter-head"><span class="eyebrow">Модель</span><b>${modelState(device.model)}</b></div></div>`}
    </div>`}
  </article>`;
}

function ServicesPanel({ name, device, d, canControl }) {
  const processes = Object.entries(device.processes || {});
  const on = processes.filter(([, p]) => p.alive).length;
  return html`<div class="services-block">
    <article class="panel with-apron" id="services">
      <div class="panel-head"><h2><${Icon} name="worker" size=${18} />Служби</h2><span class="head-note">${on} з ${processes.length} працюють</span></div>
      <div class="rows">
        ${processes.map(([process, p]) => html`<${ServiceRow} key=${process} name=${name} process=${process} p=${p} d=${d}
          canControl=${canControl && CONTROLLED[name].includes(process)} />`)}
      </div>
    </article>
    <div class="apron"><${AudioSection} name=${name} alive=${Boolean(device.processes?.node?.alive)} canControl=${canControl} /></div>
  </div>`;
}

// ---------- Звук пристрою: вантажиться, коли блок розкривають ----------
function AudioSection({ name, alive, canControl }) {
  const [open, setOpen] = useState(false);
  return html`<details class="small device-audio-box" onToggle=${event => setOpen(event.currentTarget.open)}>
    <summary>Звук: вхід, гул</summary>
    ${open && html`<${AudioSettings} name=${name} alive=${alive} canControl=${canControl} />`}
  </details>`;
}

// «(plughw:0,0)» = «(hw:0,0)»; зайнята карта з /proc має іншу назву, але той самий порт.
const alsa = text => text.toLowerCase().replace("(plughw:", "(hw:");
const port = text => (alsa(text).match(/\(hw:\d+,\d+\)/) || [])[0];
function matchDevice(key, chosen, list = []) {
  if (chosen === "null" && key === "RADIO_OUTPUT_DEVICE") return "null";
  const found = list.find(x => x.name === chosen) || list.find(x => chosen && alsa(x.name).includes(alsa(chosen)))
    || list.find(x => chosen && port(chosen) && port(x.name) === port(chosen));
  return found ? found.name : chosen;
}

function AudioSettings({ name, alive, canControl }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [values, setValues] = useState({});
  const [saved, setSaved] = useState({});
  const [result, setResult] = useState("");
  const [humResult, setHumResult] = useState("");
  async function load() {
    try {
      const loaded = await request(`/api/devices/${name}/audio`);
      const initial = {};
      for (const [key, list] of [["RADIO_INPUT_DEVICE", loaded.devices?.inputs], ["RADIO_OUTPUT_DEVICE", loaded.devices?.outputs]])
        initial[key] = loaded.settings.values[key] ? matchDevice(key, loaded.settings.values[key], list) : "";
      setData(loaded); setValues(initial); setSaved(initial); setError(null);
    } catch (failure) { setError(failure.message); }
  }
  useEffect(() => { load(); }, [name]);
  if (error) return html`<p class="bad-text small">${error}</p>`;
  if (!data) return html`<p class="muted small">Читаю пристрої…</p>`;
  const { settings, devices: found } = data;
  const changed = Object.keys(values).some(key => values[key] !== saved[key]);
  const field = (key, title, list = []) => {
    const env = settings.env_override.includes(key), chosen = values[key];
    const system = list.find(x => x.default);
    const options = [["", `Системний${system ? ` (${system.name})` : ""}`], ...list.map(x => [x.name, x.name])];
    if (key === "RADIO_OUTPUT_DEVICE" && !options.some(o => o[0] === "null")) options.push(["null", "У порожнечу (без звуку)"]);
    if (chosen && !options.some(o => o[0] === chosen)) options.push([chosen, `${chosen} — не знайдено`]);
    return html`<label>${env ? `${title} · задано в .env` : title}
      <select value=${chosen} disabled=${env} onChange=${e => { setValues({ ...values, [key]: e.currentTarget.value }); setResult(""); }}>
        ${options.map(([value, text]) => html`<option value=${value}>${text}</option>`)}
      </select></label>`;
  };
  // Новий звук діє після перезапуску ефіру: пропонуємо його одразу.
  const restartOffer = (text, setText) => (alive && canControl
    ? html`${text}<${ActionButton} class="ghost small-button" busyText="Перезапускаю…" onClick=${async () => {
        setText("Ефір перезапускається…");
        setText(await runService(name, "node", "restart") ? "Ефір працює з новим звуком." : "Перезапуск не підтверджено, перевірте стан.");
      }}>Перезапустити ефір<//>`
    : `${text}Діятиме з наступного запуску ефіру.`);
  async function save() {
    const next = await request(`/api/devices/${name}/audio`, "PUT", { expected_revision: settings.revision, values });
    settings.revision = next.revision;
    setSaved(values);
    setResult(restartOffer("Збережено. ", setResult));
  }
  async function hum(event) {
    const enabled = event.currentTarget.checked;
    try {
      await request(`/api/devices/${name}/highpass`, "PUT", { enabled });
      setData({ ...data, highpass: enabled });
      setHumResult(restartOffer(enabled ? "Увімкнено. " : "Вимкнено. ", setHumResult));
    } catch (failure) { setHumResult(failure.message); }
  }
  const muted = (data.mixer?.controls || []).some(c => c.switch === false);
  return html`<div class="device-audio">
    ${data.error ? html`<p class="bad-text small">${data.error}</p>`
      : !(found?.inputs || []).length && html`<p class="bad-text small">Звукових входів немає: ефір тут не запрацює.</p>`}
    ${field("RADIO_INPUT_DEVICE", "Вхід ефіру", found?.inputs)}
    ${field("RADIO_OUTPUT_DEVICE", "Вихід передачі", found?.outputs)}
    ${changed && html`<${ActionButton} class="ghost small-button" busyText="Зберігаю…" onClick=${save}>Зберегти<//>`}
    ${result && html`<p class="muted small">${result}</p>`}
    ${muted && html`<p class="bad-text small">Запис на звуковій карті вимкнено — ефір нічого не чує.</p>`}
    <label class="switch"><input type="checkbox" checked=${Boolean(data.highpass)} onChange=${hum} />Зрізати гул і дзижчання: нижче 200 Гц та 250/350/450/550 Гц</label>
    ${humResult && html`<p class="muted small">${humResult}</p>`}
  </div>`;
}


function DevicesPanel({ d, launcher, session }) {
  // Панель показує пристрій, на якому працює сама (зазвичай Pi).
  const name = d?.self || (d?.pi ? "pi" : "mac");
  const device = d?.[name];
  const canControl = name === "pi" || launcher?.mode === "r345";
  if (!device) return html`<article id="devices" class="panel device-hero"><p class="muted">Читаю стан пристрою…</p></article>`;
  const actions = html`<${ActionButton} class="ghost small-button" onClick=${() => refresh(DEVICES)}>Оновити<//>`;
  return html`<${DeviceHero} name=${name} device=${device} session=${session} actions=${actions} />
    ${device.reachable && html`<${ServicesPanel} name=${name} device=${device} d=${d} canControl=${canControl} />`}`;
}

// ---------- Оновлення: код radio345 з GitHub, система, Tailscale, перезавантаження ----------
function UpdatesPanel({ d, piUpdates }) {
  if (d?.self !== "pi") return null;
  const notes = [], rows = piSelfRows(piUpdates, notes);
  const fresh = rows.filter(r => r.props?.tone === "new").length;
  return html`<article class="panel" id="updates">
    <div class="panel-head"><h2><${Icon} name="code" size=${18} />Оновлення</h2>
      <span class="head-note">${fresh ? html`<${Chip} tone="new">є нове: ${fresh}<//>` : "усе актуально"}</span></div>
    <div class="rows">${rows}</div>
    ${notes.filter(Boolean).map(text => html`<p class="warn-text small">${text}</p>`)}
  </article>`;
}

const upRow = (icon, title, text, tone, action) =>
  html`<${Row} tone=${tone} icon=${html`<${Icon} name=${icon} size=${18} />`} title=${title} text=${text}>${action}<//>`;

function piSelfRows(u, notes) {
  if (!u) return [upRow("code", "Оновлення", "стан недоступний", "warn")];
  const rows = [], c = u.code, s = u.system, packages = s.packages || [];
  const post = path => async () => { await request(path, "POST"); await refresh("/api/pi/updates"); };
  const btn = (question, path, text = "Оновити") => html`<${ArmedButton} class="small-button accent-button" question=${question} onConfirm=${post(path)}>${text}<//>`;
  if (!c.git) {
    rows.push(upRow("code", "radio345", "не під'єднано до GitHub", "warn"));
    notes.push("Один раз на Pi: sh deploy/hub/git-setup.sh");
  } else if (c.active) rows.push(upRow("code", "radio345", `оновлення: ${UPDATE_PHASE[c.phase] || "…"}`, "busy"));
  else if (c.available) rows.push(upRow("code", "radio345", html`є новіший <code>${short(c.available)}</code> · зараз <code>${short(c.commit)}</code>`, "new",
    btn("Перезапустити служби?", "/api/pi/updates/code")));
  else rows.push(upRow("code", "radio345", html`актуальний · <code>${short(c.commit)}</code>`, "ok"));
  if (c.phase === "failed") notes.push(c.error);
  if (c.phase === "done" && c.units?.length) notes.push("Змінилися файли служб: на Pi один раз sudo sh deploy/hub/install.sh --units");
  if (c.phase === "done" && c.restart_failed?.length) notes.push(`Не перезапустилися: ${c.restart_failed.join(", ")}`);
  const check = html`<${ActionButton} class="ghost small-button" onClick=${post("/api/pi/updates/system/check")}>Перевірити<//>`;
  if (!s.installed) {
    rows.push(upRow("system", "Система", "оновлення кнопкою не встановлено", "warn"));
    notes.push("Один раз на Pi: sudo sh deploy/hub/install.sh --updates і sudo sh deploy/hub/control.sh");
  } else if (SYSTEM_PHASE[s.phase]) rows.push(upRow("system", "Система", SYSTEM_PHASE[s.phase], "busy"));
  else if (!s.checked_at) rows.push(upRow("system", "Система", "ще не перевірялась", "", check));
  else {
    const when = `перевірено ${ago(now() - s.checked_at)} тому`;
    rows.push(packages.length
      ? upRow("system", "Система", html`${packages.length} оновлень · ${when}
          <details class="packages"><summary>що саме</summary><ul class="update-packages">${packages.map(p =>
            html`<li><b>${p.name}</b> ${p.current || "нове"} → ${p.new}</li>`)}</ul></details>`, "new",
          btn("Оновити систему?", "/api/pi/updates/system/upgrade"))
      : upRow("system", "Система", `актуальна · ${when}`, "ok", check));
  }
  if (s.phase === "failed" && s.error) notes.push(s.error);
  const t = s.tailscale || {};
  if (t.installed) rows.push(upRow("network", "Tailscale", t.available ? `${t.installed} → ${t.available}, оновиться з системою` : t.installed,
    t.available ? "new" : "ok"));
  if (s.reboot_required) rows.push(upRow("power", "Перезавантаження", "потрібне після оновлення системи", "warn",
    html`<${ArmedButton} class="ghost small-button" question="Pi зникне на хвилину?" onConfirm=${async () => {
      await request("/api/pi/reboot", "POST"); note("Pi перезавантажується"); }}>Перезавантажити<//>`));
  return rows;
}

// ---------- Моделі й потоки, Telegram (зі знімка діагностики приймача) ----------
const GAUGE_TONE = { ready: "ok", loading: "warn", waiting: "warn", paused: "warn", disabled: "", error: "bad" };
function ModelsPanel({ data, launcher }) {
  const d = data.diagnostics || {}, g = d.gauges || {};
  const fresh = d.updated_at && now() - d.updated_at < 120;
  const alive = value => (!fresh ? ["немає свіжих даних", "warn"] : value === false ? ["зупинено", "bad"] : value === true ? ["працює", "ok"] : ["—", ""]);
  const [asr, asrTone] = alive(g["workers.transcriber_alive"]);
  const [tg, tgTone] = alive(g["workers.telegram_alive"]);
  const frames = g["audio.frames_dropped"] ?? 0, segments = g["audio.segments_dropped"] ?? 0;
  const model = (key, where) => {
    const state = g[`models.${key}`];
    return { value: shortModel(data.models?.[key]), extra: [where, MODEL_STATE[state] || state].filter(Boolean).join(" · "), tone: GAUGE_TONE[state] ?? "" };
  };
  const whisper = model("whisper", "на Mac"), qwen = model("qwen", "");
  return html`<article class="panel" id="workers">
    <div class="panel-head"><h2><${Icon} name="asr" size=${18} />Моделі й потоки</h2></div>
    <div class="stat-row tiles-2">
      <${StatTile} main label="Whisper" value=${whisper.value} extra=${whisper.extra} tone=${whisper.tone} />
      <${StatTile} label="Qwen" value=${qwen.value} extra=${qwen.extra || "—"} tone=${qwen.tone} />
    </div>
    <div class="rows compact">
      ${upRow("wave", "Розпізнавання", "черга фраз → Whisper → текст", asrTone, html`<${Chip} tone=${asrTone}>${asr}<//>`)}
      ${upRow("telegram", "Відправка в Telegram", "голосові й виправлення", tgTone, html`<${Chip} tone=${tgTone}>${tg}<//>`)}
      ${upRow("disk", "Втрати звуку", "кадри / сегменти за сесію", frames || segments ? "bad" : "ok",
        html`<${Chip} tone=${frames || segments ? "bad" : "ok"} mono>${num(frames)} / ${num(segments)}<//>`)}
    </div>
    <details class="apron-details"><summary>Технічне</summary>
      <dl class="tech">
        <dt>Службами керує</dt><dd>${SERVICE_MODE[launcher?.mode] || launcher?.mode || "—"}</dd>
        <dt>Сесія приймача</dt><dd>${d.started_at ? `з ${stamp(d.started_at)}` : "—"}</dd>
        <dt>Ревізія словників</dt><dd><code>${g["dictionaries.revision"] ?? "—"}</code></dd>
        <dt>Ревізія списків</dt><dd><code>${g["text_lists.revision"] ?? "—"}</code></dd>
        <dt>Ревізія налаштувань</dt><dd><code>${g["runtime_settings.revision"] ?? "—"}</code></dd>
      </dl>
    </details>
  </article>`;
}

function TelegramPanel({ data }) {
  const c = data.diagnostics?.counters || {}, t = data.telegram_sync || {};
  const pollFailures = Object.entries(c).filter(([k]) => k.startsWith("telegram.getUpdates.") && !k.endsWith("attempts") && !k.endsWith("http_200"))
    .reduce((sum, [, v]) => sum + v, 0);
  const blocked = c["telegram.recipient_blocked"] || 0;
  async function sync(mode) {
    const result = await request(`/api/telegram-sync/${mode}`, "POST");
    note(mode === "retry" ? `Повернуто в чергу: ${result.count}. Приймач оновить повідомлення у фоні.` : `Пропущено: ${result.count}. Текст у базі збережено.`);
    await refresh("/api/overview");
  }
  const healthy = !t.exhausted && !pollFailures;
  return html`<article class="panel" id="telegram">
    <div class="panel-head"><h2><${Icon} name="telegram" size=${18} />Telegram</h2>
      <span class="head-note"><${Chip} tone=${healthy ? "ok" : "bad"}>${healthy ? "без збоїв" : "є збої"}<//></span></div>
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
    ${t.skipped > 0 && html`<p class="muted small">Пропущено за вашим рішенням: ${t.skipped} оновлень старих копій. Нова правка знову стане в чергу.</p>`}
    ${t.exhausted > 0 && html`
      <p class="muted small">Вичерпано 8 спроб оновити виправлений текст у старих повідомленнях. Правки в базі збережені. Оберіть повтор або пропуск цих оновлень.</p>
      <div class="row-actions">
        <${ActionButton} class="ghost" onClick=${() => sync("retry")}>Повторити невдалі оновлення<//>
        <${ArmedButton} question="Пропустити? Ще раз" onConfirm=${() => sync("skip")}>Пропустити ці оновлення<//>
      </div>`}
    <button type="button" class="link-button small" onClick=${() => navigate("storage", { anchor: "telegram-retention" })}>Автоочищення копій у Telegram →</button>
  </article>`;
}

// Ресурс, що опитується частіше (fast мс), поки busy(дані) — напр. триває оновлення.
function useLive(path, busy, fast = 2000) {
  const r = useResource(path || null, path && busy(resource(path).data.peek()) ? fast : 10000);
  return r.data.value;
}

export default function System() {
  const devices = useResource(DEVICES, 10000).data.value;
  const piUpdates = useLive(devices?.self === "pi" && "/api/pi/updates",
    u => u && (u.code?.active || Boolean(SYSTEM_PHASE[u.system?.phase])), 3000);
  const launcher = useResource("/api/launcher", 30000).data.value;
  const data = useResource("/api/overview", 10000).data.value;
  return html`<div class="system-page">
    <div class="sys-main">
      <div class="sys-col">
        <${DevicesPanel} d=${devices} launcher=${launcher} session=${data?.diagnostics?.started_at} />
        ${data && html`<${TelegramPanel} data=${data} />`}
      </div>
      <div class="sys-col">
        <${UpdatesPanel} d=${devices} piUpdates=${piUpdates} />
        ${data && html`<${ModelsPanel} data=${data} launcher=${launcher} />`}
      </div>
    </div>
  </div>`;
}
