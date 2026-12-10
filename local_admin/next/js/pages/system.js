// «Служби → Стан»: де працює система (Mac, Pi), служби кожного пристрою, оновлення, моделі й Telegram.
// Дані оновлюються за таймером, але картки не перебудовуються: розкриті блоки, вибір звуку
// й кнопки «натисніть ще раз» лишаються як були.
import { html, signal, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { put, refresh, resource, useResource } from "../store.js";
import { navigate } from "../router.js";
import { ActionButton, ArmedButton, KV, Panel, Pill, StateRow, note } from "../ui.js";
import { ago, fix, now, num, size, sleep, stamp, storageSize } from "../format.js";

const DEVICES = "/api/devices";
const PROCESS_NAMES = { node: "Ефір", asr: "Розпізнавання й бот", panel: "Панель", api: "API Mini App", tunnel: "Тунель Mini App", worker: "Whisper" };
const CONTROLLED = { mac: ["worker", "node", "asr", "api", "tunnel"], pi: ["node", "asr", "panel", "api", "tunnel"] };
const VERB_TEXT = { start: "Запустити", stop: "Зупинити", restart: "Перезапустити" };
const VERB_ICON = { start: "▶", stop: "■", restart: "↻" };
const PENDING_TEXT = { start: "запускається…", stop: "зупиняється…", restart: "перезапускається…" };
const HOME_CORE = ["asr", "api", "node"];   // без них дім працює не повністю
const MOVE_PHASE = { checking: "перевіряю", stopping: "зупиняю служби", copying: "копіюю базу", installing: "записую базу",
  starting: "запускаю служби", rolling_back: "повертаю, як було" };
const MODE_NAMES = { pi: "Працює Pi", mac: "Усе на Mac", off: "Вимкнено" };
const MODE_HINTS = { pi: "Ефір, бот і база — на Pi, Mac лише розпізнає (Whisper).", mac: "Усе працює на Mac, Pi відпочиває.",
  off: "Ефір, бот і розпізнавання зупинено на обох. Панель працює." };
const UPDATE_PHASE = { copying: "беру з GitHub", sending: "передаю на Pi", checking: "перевіряю", restarting: "перезапускаю служби" };
const SYSTEM_PHASE = { checking: "перевіряю оновлення…", upgrading: "оновлюю систему, кілька хвилин…" };
const SERVICE_MODE = { r345: "r345", systemd: "systemd (Pi)", none: "запущено окремо" };
const SERVICE_WAIT_S = 40;
const deviceTitle = name => (name === "pi" ? "Pi" : "Mac");
const short = value => (value || "—").slice(0, 7);
const shortModel = name => (name || "—").replace(/^mlx-community\//, "").replace(/-mlx$/, "");

// Команда службі видима від натискання до підтвердженого результату, а не до відповіді на запит.
const pending = signal({});
// Питання про перенесення дому — у картці пристрою, куди переносимо.
const moveAsk = signal(null);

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

function serviceNeed(name, process, p, d) {
  if (process === "panel") return p.alive ? "працює" : "зупинено";
  const home = d.marker || d.home;
  if (p.blocked && !p.alive) return ["asr", "api"].includes(process) && home && home !== name ? `дім на ${deviceTitle(home)}` : "зайнято на іншому пристрої";
  if (process === "tunnel") return p.alive ? "працює" : d.mode === name ? "за потреби" : "не потрібно";
  if (!d.needed) return p.alive ? "працює" : "зупинено";
  return p.alive ? (d.needed[name].includes(process) ? "працює" : "працює поза обраним режимом") : "зупинено";
}

// ---------- Режим: де працює система ----------
function ModeBar({ d, locked }) {
  const [busy, setBusy] = useState(false);
  async function choose(mode) {
    const home = d.marker || d.home;
    if (mode !== "off" && d.configured && home && home !== mode) {   // база має переїхати
      const check = await request(`/api/home-move/check?target=${mode}`);
      if (check.problems.length) { note(check.problems.join(" ")); return; }
      moveAsk.value = { target: mode, warnings: check.warnings };
      return;
    }
    setBusy(true); moveAsk.value = null;
    try {
      const result = await request(`/api/devices-mode/${mode}`, "POST");
      note(result.note || `${MODE_NAMES[mode]}: служби перемикаються.`);
    } finally { setBusy(false); refresh(DEVICES).catch(() => {}); }
    setTimeout(() => refresh(DEVICES).catch(() => {}), 12000);
  }
  const modes = d.configured ? ["pi", "mac", "off"] : ["mac", "off"];
  return html`<div class="mode-bar">
    <div class="segmented" role="group" aria-label="Де працює система">
      ${modes.map(mode => {
        const props = { key: mode, class: d.mode === mode ? "selected" : "", title: MODE_HINTS[mode], "aria-pressed": d.mode === mode, disabled: busy || locked };
        return mode === "off"
          ? html`<${ArmedButton} ...${props} question="Зупинити все?" onConfirm=${() => choose(mode)}>${MODE_NAMES[mode]}<//>`
          : html`<${ActionButton} ...${props} onClick=${() => choose(mode)}>${MODE_NAMES[mode]}<//>`;
      })}
    </div>
    <p class="muted small">${MODE_HINTS[d.mode] || "Виберіть, де має працювати система."}</p>
  </div>`;
}

// Перенесення дому (бази, бота, ефіру) між пристроями: хід і помилки.
function MoveState({ move }) {
  if (!move) return null;
  const route = move.target ? `${deviceTitle(move.source)} → ${deviceTitle(move.target)}` : "";
  const phase = MOVE_PHASE[move.phase] || move.phase;
  const text = move.active ? `Перенесення ${route}: ${phase}…`
    : move.interrupted ? `Перенесення ${route} перервано на кроці «${phase}».`
    : move.phase === "rolled_back" ? `Перенесення ${route} не вдалося, усе повернуто. ${move.error}`
    : move.phase === "failed" ? `Перенесення ${route} не вдалося, перевірте пристрої. ${move.error}` : "";
  if (!text) return null;
  const bad = move.interrupted || ["failed", "rolled_back"].includes(move.phase);
  return html`<div class=${`move-state${bad ? " bad" : ""}`} role="status">
    <span>${text}</span>
    ${move.interrupted && html`<${ArmedButton} question="Повернути? Ще раз"
      onConfirm=${async () => { await request("/api/home-move/rollback", "POST"); await refresh("/api/home-move"); }}>Повернути, як було<//>`}
  </div>`;
}

function MoveQuestion({ name }) {
  const ask = moveAsk.value;
  return html`<div class="device-ask">
    <p>Перенести все на ${deviceTitle(name)}? Бот, Mini App та ефір кілька хвилин не працюватимуть.</p>
    ${ask.warnings.length > 0 && html`<ul class="small">${ask.warnings.map(w => html`<li>${w}</li>`)}</ul>`}
    <div class="row-actions">
      <${ActionButton} onClick=${async () => {
        moveAsk.value = null;
        await request("/api/home-move", "POST", { target: name, accept_warnings: true });
        await refresh("/api/home-move");
      }}>Перенести<//>
      <button type="button" class="ghost" onClick=${() => { moveAsk.value = null; }}>Скасувати</button>
    </div>
  </div>`;
}

// ---------- Картка пристрою ----------
function ServiceRow({ name, process, p, d, canControl }) {
  const waiting = pending.value[`${name}/${process}`];
  const state = waiting ? PENDING_TEXT[waiting] : serviceNeed(name, process, p, d);
  const verbs = !canControl ? [] : p.alive ? (d.self === "pi" && process === "panel" ? ["restart"] : ["restart", "stop"]) : ["start"];
  const run = verb => runService(name, process, verb).catch(error => note(error.message));
  return html`<div class="service-row">
    <span class=${`service-dot${waiting ? " wait" : p.alive ? " on" : ""}`}></span>
    <span>${PROCESS_NAMES[process] || process}</span>
    <span class="muted small">${state}</span>
    <span class="service-buttons">
      ${verbs.map(verb => {
        const label = `${VERB_TEXT[verb]}: ${PROCESS_NAMES[process]} на ${deviceTitle(name)}`;
        const title = VERB_TEXT[verb] + (d.self === "pi" && verb === "stop" ? " (до перезавантаження Pi)" : "");
        const props = { key: verb, class: "ghost icon-button", title, "aria-label": label, disabled: Boolean(waiting) };
        // Запуск і перезапуск — одразу; зупинка й відкриття публічної адреси — другим натисканням.
        if (verb === "stop") return html`<${ArmedButton} ...${props} question="Точно?" onConfirm=${() => run(verb)}>${VERB_ICON[verb]}<//>`;
        if (process === "tunnel") return html`<${ArmedButton} ...${props} question="Відкрити?" onConfirm=${() => run(verb)}>${VERB_ICON[verb]}<//>`;
        return html`<button type="button" ...${props} onClick=${() => run(verb)}>${VERB_ICON[verb]}</button>`;
      })}
    </span>
  </div>`;
}

function homeBadge(name, d, device) {
  const home = d.home === name || d.home === "both" || (!d.home && d.marker === name);
  if (!device.reachable) return [home, html`<${Pill} tone="bad">недоступна<//>`];
  if (home && HOME_CORE.some(n => pending.value[`${name}/${n}`])) return [home, html`<${Pill} tone="warn">зміна стану…<//>`];
  if (home) {
    const missing = HOME_CORE.some(n => device.processes[n] && !device.processes[n].alive);
    return [home, html`<${Pill} tone=${missing ? "warn" : "ok"}>${d.home === "both" ? "працює на двох!" : d.home ? "працює тут" : "дім, зупинено"}<//>`];
  }
  return [home, html`<${Pill} tone="off">запасний<//>`];
}

// Модель Whisper на пристрої: рядок або { state }.
const MODEL_STATE = { ready: "готова", loading: "завантажується", waiting: "чекає модель", paused: "віддано лабораторії" };
function modelText(model) {
  const state = typeof model === "object" && model ? model.state : model;
  return state ? `модель: ${MODEL_STATE[state] || state}` : "";
}

function DeviceCard({ name, d, moving, canControl, piBackups }) {
  const device = d[name];
  if (!device) return html`<div class="device"><div class="device-head"><h3>${deviceTitle(name)}</h3><${Pill} tone="off">не налаштовано<//></div>
    <p class="muted small">Додайте RADIO345_PI_SSH у .env на Mac.</p></div>`;
  const [home, badge] = homeBadge(name, d, device);
  const processes = Object.entries(device.processes || {});
  const on = processes.filter(([, p]) => p.alive).length;
  const facts = [`вільно ${storageSize(device.disk_free)}`, device.temp_c == null ? "" : `${fix(device.temp_c, 1)} °C`,
    modelText(device.model)].filter(Boolean).join(" · ");
  const ask = moveAsk.value?.target === name && d.configured && !home && device.reachable && !moving;
  return html`<div class=${`device${home ? " home" : ""}`}>
    <div class="device-head"><h3>${deviceTitle(name)}</h3>${badge}</div>
    ${!device.reachable ? html`<p class="muted small">${device.error || ""}</p>` : html`
      <p class="device-line">Служб працює: ${on} з ${processes.length}</p>
      <p class="muted small">Подій ${device.events == null ? "—" : num(device.events)} · остання ${device.last_event ? ago(now() - device.last_event) : "—"}${device.queue ? ` · у черзі ${num(device.queue)}` : ""}</p>
      <div class="service-list">
        ${processes.map(([process, p]) => html`<${ServiceRow} key=${process} name=${name} process=${process} p=${p} d=${d}
          canControl=${canControl && CONTROLLED[name].includes(process)} />`)}
      </div>
      <p class="muted small">${facts}</p>
      <${AudioSection} name=${name} alive=${Boolean(device.processes?.node?.alive)} canControl=${canControl} />`}
    ${name === "pi" && piBackups?.count > 0 && html`<p class="muted small">Копії баз Pi на Mac: ${num(piBackups.count)} з ${num(piBackups.keep)} · ${storageSize(piBackups.bytes)}${piBackups.age_h == null ? "" : ` · остання ${num(Math.round(piBackups.age_h))} год тому`}</p>`}
    ${ask && html`<${MoveQuestion} name=${name} />`}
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

// ---------- Усі служби пристрою (r345) ----------
function LauncherActions({ launcher }) {
  const own = launcher?.mode === "r345";
  const hint = own ? "Зупинка закриє й цю панель; запустити знову: ./r345 up."
    : launcher?.mode === "systemd" ? "Службами керує systemd: sudo systemctl restart radio345-…" : "Панель запущено окремо, без r345.";
  async function waitForComeback() {
    // Панель перезапускається разом з усіма службами; сесія зберігається.
    for (let i = 0; i < 90; i++) {
      await sleep(2000);
      try { const s = await request("/api/launcher"); if (s.mode === "r345" && i > 2) { location.reload(); return; } } catch (_) { /* ще перезапускається */ }
    }
    note("Панель не повернулась за 3 хв. Перевірте вікно r345.");
  }
  return html`<details class="small device-all">
    <summary>Усі служби цього пристрою</summary>
    <p class="muted small">${hint}</p>
    <div class="row-actions">
      <${ArmedButton} disabled=${!own} question="Перезапустити? Ще раз" onConfirm=${async () => {
        await request("/api/launcher/restart", "POST");
        note("Перезапуск… Сторінка оновиться сама, коли панель повернеться.");
        waitForComeback();
      }}>↻ Перезапустити всі служби<//>
      <${ArmedButton} class="danger" disabled=${!own} question="Зупинити й цю панель? Ще раз" onConfirm=${async () => {
        await request("/api/launcher/stop", "POST");
        note("Служби зупиняються. Запустити знову: ./r345 up у папці проєкту.");
      }}>⏻ Зупинити всі служби<//>
    </div>
  </details>`;
}

function DevicesPanel({ d, move, piBackups, launcher }) {
  const moving = Boolean(move?.active || move?.interrupted);
  const pi = d?.self === "pi";
  const canControl = name => name === "pi" || launcher?.mode === "r345";
  let body;
  if (!d) body = html`<p class="muted">Читаю стан пристроїв… Pi може відповідати до 12 с.</p>`;
  else if (pi) body = html`<div class="device-grid single"><${DeviceCard} name="pi" d=${d} moving=${false} canControl=${true} piBackups=${null} /></div>`;
  else if (!d.mac) body = html`<p class="muted small">Керування пристроями — у панелі на Mac.</p>`;
  else body = html`
    <${MoveState} move=${move} />
    <${ModeBar} d=${d} locked=${moving} />
    <div class="device-grid">
      <${DeviceCard} name="mac" d=${d} moving=${moving} canControl=${canControl("mac")} piBackups=${null} />
      <${DeviceCard} name="pi" d=${d} moving=${moving} canControl=${true} piBackups=${piBackups} />
    </div>`;
  return html`<${Panel} id="devices" title="Пристрої" actions=${html`<${ActionButton} class="ghost small-button"
      onClick=${() => refresh(`${DEVICES}`)}>Оновити<//>`}>
    ${body}
    ${!pi && html`<${LauncherActions} launcher=${launcher} />`}
  <//>`;
}

// ---------- Оновлення: код Mac, код Pi, система Pi ----------
function UpdatesPanel({ d, macUpdate, piUpdate, piUpdates }) {
  if (!d) return null;
  const rows = [], notes = [];
  if (d.mac && macUpdate) {
    const m = macUpdate;
    if (m.active) rows.push(html`<${StateRow} title="Код Mac" text=${`оновлення: ${UPDATE_PHASE[m.phase] || "…"}`} tone="busy" />`);
    else if (m.available) rows.push(html`<${StateRow} title="Код Mac" text=${`на GitHub новіший ${short(m.available)}`} tone="new">
      <${ArmedButton} class="ghost small-button" question="Перезапустити служби?" onConfirm=${async () => {
        await request("/api/devices/mac/update", "POST"); await refresh("/api/devices/mac/update"); }}>Оновити<//><//>`);
    else rows.push(html`<${StateRow} title="Код Mac" text="актуальний" />`);
    if (m.phase === "failed") notes.push(m.error);
    if (m.phase === "done" && m.supervisor) notes.push("Змінився сам r345: ./r345 stop, потім ./r345 up");
  }
  if (d.mac && d.configured && piUpdate) {
    const u = piUpdate;
    if (u.active) rows.push(html`<${StateRow} title="Код Pi" text=${`оновлення: ${UPDATE_PHASE[u.phase] || "…"}`} tone="busy" />`);
    else if (d.code_matches === false) rows.push(html`<${StateRow} title="Код Pi" tone="new"
      text=${`інший: ${short(d.pi?.commit)}, на Mac ${short(d.mac.commit)}`}>
      <${ActionButton} class="ghost small-button" onClick=${async () => {
        await request("/api/devices/pi/update", "POST"); await refresh("/api/devices/pi/update"); }}>Оновити код Pi<//><//>`);
    else rows.push(html`<${StateRow} title="Код Pi" text=${d.code_matches ? "як на Mac" : "—"} />`);
    if (u.phase === "failed") notes.push(u.error);
    if (u.phase === "done" && u.units?.length) notes.push("Змінилися файли служб: на Pi один раз sudo sh deploy/hub/install.sh --units");
  }
  if (d.self === "pi") rows.push(...piSelfRows(piUpdates, notes));
  if (!rows.length) return null;
  return html`<${Panel} id="updates" title="Оновлення" class="sys">
    <div class="state-list">${rows}</div>
    ${notes.filter(Boolean).map(text => html`<p class="warn-text small">${text}</p>`)}
  <//>`;
}

// Панель на самій Pi: код radio345 з GitHub, система (apt, разом із Tailscale), перезавантаження.
function piSelfRows(u, notes) {
  if (!u) return [html`<${StateRow} title="Оновлення" text="стан недоступний" tone="warn" />`];
  const rows = [], c = u.code, s = u.system, packages = s.packages || [];
  const post = path => async () => { await request(path, "POST"); await refresh("/api/pi/updates"); };
  if (!c.git) {
    rows.push(html`<${StateRow} title="radio345" text="не під'єднано до GitHub" tone="warn" />`);
    notes.push("Один раз на Pi: sh deploy/hub/git-setup.sh");
  } else if (c.active) rows.push(html`<${StateRow} title="radio345" text=${`оновлення: ${UPDATE_PHASE[c.phase] || "…"}`} tone="busy" />`);
  else if (c.available) rows.push(html`<${StateRow} title="radio345" text=${`є новіший ${short(c.available)} · зараз ${short(c.commit)}`} tone="new">
    <${ArmedButton} class="ghost small-button" question="Перезапустити служби?" onConfirm=${post("/api/pi/updates/code")}>Оновити<//><//>`);
  else rows.push(html`<${StateRow} title="radio345" text=${`актуальний · ${short(c.commit)}`} />`);
  if (c.phase === "failed") notes.push(c.error);
  if (c.phase === "done" && c.units?.length) notes.push("Змінилися файли служб: на Pi один раз sudo sh deploy/hub/install.sh --units");
  if (c.phase === "done" && c.restart_failed?.length) notes.push(`Не перезапустилися: ${c.restart_failed.join(", ")}`);
  const check = html`<${ActionButton} class="ghost small-button" onClick=${post("/api/pi/updates/system/check")}>Перевірити<//>`;
  if (!s.installed) {
    rows.push(html`<${StateRow} title="Система" text="оновлення кнопкою не встановлено" tone="warn" />`);
    notes.push("Один раз на Pi: sudo sh deploy/hub/install.sh --updates і sudo sh deploy/hub/control.sh");
  } else if (SYSTEM_PHASE[s.phase]) rows.push(html`<${StateRow} title="Система" text=${SYSTEM_PHASE[s.phase]} tone="busy" />`);
  else if (!s.checked_at) rows.push(html`<${StateRow} title="Система" text="ще не перевірялась">${check}<//>`);
  else {
    const when = `перевірено ${ago(now() - s.checked_at)} тому`;
    rows.push(packages.length
      ? html`<${StateRow} title="Система" text=${`${packages.length} оновлень · ${when}`} tone="new">
          <${ArmedButton} class="ghost small-button" question="Оновити систему?" onConfirm=${post("/api/pi/updates/system/upgrade")}>Оновити<//><//>`
      : html`<${StateRow} title="Система" text=${`актуальна · ${when}`}>${check}<//>`);
    if (packages.length) rows.push(html`<details class="small"><summary>Що оновиться</summary>
      <ul class="update-packages">${packages.map(p => html`<li>${p.name} ${p.current || "нове"} → ${p.new}</li>`)}</ul></details>`);
  }
  if (s.phase === "failed" && s.error) notes.push(s.error);
  const t = s.tailscale || {};
  if (t.installed) rows.push(html`<${StateRow} title="Tailscale" text=${t.available ? `${t.installed} → ${t.available}, оновиться з системою` : t.installed}
    tone=${t.available ? "new" : ""} />`);
  if (s.reboot_required) rows.push(html`<${StateRow} title="Перезавантаження" text="потрібне після оновлення системи" tone="warn">
    <${ArmedButton} class="ghost small-button" question="Pi зникне на хвилину?" onConfirm=${async () => {
      await request("/api/pi/reboot", "POST"); note("Pi перезавантажується"); }}>Перезавантажити<//><//>`);
  return rows;
}

// ---------- Служби й моделі, Telegram (зі знімка діагностики приймача) ----------
function WorkersPanel({ data, launcher }) {
  const d = data.diagnostics || {}, g = d.gauges || {};
  const fresh = d.updated_at && now() - d.updated_at < 120;
  const alive = value => (!fresh ? ["немає свіжих даних", ""] : value === false ? ["зупинено", "bad"] : value === true ? ["працює", "ok"] : ["—", ""]);
  const [asr, asrTone] = alive(g["workers.transcriber_alive"]);
  const [tg, tgTone] = alive(g["workers.telegram_alive"]);
  const dropped = g["audio.frames_dropped"] || g["audio.segments_dropped"];
  return html`<${Panel} id="workers" title="Служби й моделі" class="sys">
    <${KV} rows=${[
      ["Службами керує", SERVICE_MODE[launcher?.mode] || launcher?.mode || "—", launcher?.mode && launcher.mode !== "none" ? "ok" : ""],
      ["Сесія приймача", d.started_at ? `з ${stamp(d.started_at)} · ${ago(now() - d.started_at)}` : "—"],
      ["Whisper", `${shortModel(data.models?.whisper)} · ${g["models.whisper"] || "—"}`],
      ["Qwen", `${shortModel(data.models?.qwen)} · ${g["models.qwen"] || "—"}`],
      ["Потік розпізнавання", asr, asrTone], ["Потік Telegram", tg, tgTone],
      ["Втрачено кадрів / сегментів", `${num(g["audio.frames_dropped"] ?? 0)} / ${num(g["audio.segments_dropped"] ?? 0)}`, dropped ? "bad" : ""],
      ["Ревізії: словники · списки · налаштування", `${g["dictionaries.revision"] ?? "—"} · ${g["text_lists.revision"] ?? "—"} · ${g["runtime_settings.revision"] ?? "—"}`],
    ]} />
  <//>`;
}

function TelegramPanel({ data }) {
  const c = data.diagnostics?.counters || {}, t = data.telegram_sync || {};
  const pollFailures = Object.entries(c).filter(([k]) => k.startsWith("telegram.getUpdates.") && !k.endsWith("attempts") && !k.endsWith("http_200"))
    .reduce((sum, [, v]) => sum + v, 0);
  async function sync(mode) {
    const result = await request(`/api/telegram-sync/${mode}`, "POST");
    note(mode === "retry" ? `Повернуто в чергу: ${result.count}. Приймач оновить повідомлення у фоні.` : `Пропущено: ${result.count}. Текст у базі збережено.`);
    await refresh("/api/overview");
  }
  return html`<${Panel} id="telegram" title="Telegram" class="sys">
    <${KV} rows=${[
      ["Надіслано голосових (сесія)", num(c["telegram.sendVoice.api_confirmed"] || 0)],
      ["Правок у черзі / не вдалося", `${num(t.pending)} / ${num(t.exhausted)}`, t.exhausted ? "bad" : t.pending ? "" : "ok"],
      ["Відомих копій повідомлень", num(t.copies)],
      ["Збоїв опитування бота", num(pollFailures), pollFailures ? "bad" : "ok"],
      ["Заблокували бота (403)", num(c["telegram.recipient_blocked"] || 0), c["telegram.recipient_blocked"] ? "bad" : ""],
      ["Службових повідомлень адміністраторам", num(c["telegram.alert_sent"] || 0)],
    ]} />
    ${t.skipped > 0 && html`<p class="muted small">Пропущено за вашим рішенням: ${t.skipped} оновлень старих копій. Нова правка знову стане в чергу.</p>`}
    ${t.exhausted > 0 && html`
      <p class="muted small">Вичерпано 8 спроб оновити виправлений текст у старих повідомленнях. Правки в базі збережені. Оберіть повтор або пропуск цих оновлень.</p>
      <div class="row-actions">
        <${ActionButton} class="ghost" onClick=${() => sync("retry")}>Повторити невдалі оновлення<//>
        <${ArmedButton} question="Пропустити? Ще раз" onConfirm=${() => sync("skip")}>Пропустити ці оновлення<//>
      </div>`}
    <button type="button" class="link-button small" onClick=${() => navigate("storage", { anchor: "telegram-retention" })}>Автоочищення копій у Telegram →</button>
  <//>`;
}

// Ресурс, що опитується частіше (fast мс), поки busy(дані) — напр. триває оновлення чи переїзд.
function useLive(path, busy, fast = 2000) {
  const r = useResource(path || null, path && busy(resource(path).data.peek()) ? fast : 10000);
  return r.data.value;
}

export default function System() {
  // Під час переїзду й оновлень стан перевіряється частіше.
  const piUpdate0 = resource("/api/devices/pi/update").data.peek(), move0 = resource("/api/home-move").data.peek();
  const devices = useResource(DEVICES, piUpdate0?.active || move0?.active ? 3000 : 10000).data.value;
  const onMac = Boolean(devices?.mac), configured = onMac && devices?.configured;
  const move = useLive(onMac && "/api/home-move", m => m?.active);
  const macUpdate = useLive(onMac && "/api/devices/mac/update", m => m?.active);
  const piUpdate = useLive(configured && "/api/devices/pi/update", u => u?.active);
  const piBackups = useResource(configured ? "/api/pi-backups" : null, 60000).data.value;
  const piUpdates = useLive(devices?.self === "pi" && "/api/pi/updates", u => u && (u.code?.active || Boolean(SYSTEM_PHASE[u.system?.phase])), 3000);
  const launcher = useResource("/api/launcher", 30000).data.value;
  const data = useResource("/api/overview", 10000).data.value;
  const updates = html`<${UpdatesPanel} d=${devices} macUpdate=${macUpdate} piUpdate=${piUpdate} piUpdates=${piUpdates} />`;
  const panels = html`<${DevicesPanel} d=${devices} move=${move} piBackups=${piBackups} launcher=${launcher} />`;
  // На самій Pi одна картка пристрою: оновлення стають поруч із нею.
  const onPi = devices?.self === "pi";
  return html`<div class="system-page">
    ${onPi ? html`<div class="pi-split">${panels}${updates}</div>` : panels}
    <div class="sys-grid">
      ${!onPi && updates}
      ${data && html`<${WorkersPanel} data=${data} launcher=${launcher} />`}
      ${data && html`<${TelegramPanel} data=${data} />`}
    </div>
  </div>`;
}
