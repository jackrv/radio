// «Люди → Користувачі»: доступ, роль, режим сповіщень, ефір і передача — рядком на людину.
// Чернетка рядка живе до збереження; нова версія з сервера скидає лише незмінені рядки.
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { ago, clock } from "../format.js";
import { ActionButton, ArmedButton, note } from "../ui.js";
import { MODES, ROLES } from "../people.js";

const TS = "/api/users/tailscale", LISTENERS = "/api/listeners";
const TRANSMIT = [["default", "Передача: власник"], ["yes", "Передача: так"], ["no", "Передача: ні"]];
const fromUser = u => ({ enabled: u.enabled, display_name: u.display_name || "", role: u.role, notify_mode: u.notify_mode,
  android_listen: !!u.android_listen, radio_transmit: u.radio_transmit === true ? "yes" : u.radio_transmit === false ? "no" : "default" });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const tsPath = (id, tail = "") => `${TS}/${encodeURIComponent(id)}${tail}`;

// «усі фрази» — лише для адміністратора.
const ModeSelect = ({ role, value, onChange, label }) => html`<select aria-label=${label} value=${value} onChange=${e => onChange(e.currentTarget.value)}>
  ${Object.entries(MODES).map(([k, v]) => html`<option key=${k} value=${k} disabled=${k === "all" && role !== "admin"}>${v}</option>`)}</select>`;
const RoleSelect = ({ value, onChange, label }) => html`<select aria-label=${label} value=${value} onChange=${e => onChange(e.currentTarget.value)}>
  ${Object.entries(ROLES).map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select>`;

function UserRow({ user, identities, devices, reload }) {
  const saved = fromUser(user);
  const [draft, setDraft] = useState(saved);
  const prev = useRef(saved);
  // Нова версія з сервера: незмінений рядок оновлюється, чернетка лишається.
  useEffect(() => { const old = prev.current; prev.current = saved; setDraft(d => (same(d, old) ? saved : d)); }, [user.version]);
  const set = patch => setDraft(d => {
    const next = { ...d, ...patch };
    if (next.notify_mode === "all" && next.role !== "admin") next.notify_mode = "commands";
    return next;
  });
  const dirty = !same(draft, saved);
  const demote = user.role === "admin" && (draft.role !== "admin" || !draft.enabled);
  async function save() {
    await request(`/api/users/${user.user_id}`, "PUT", { ...draft,
      radio_transmit: draft.radio_transmit === "default" ? null : draft.radio_transmit === "yes", expected_version: user.version });
    await reload(); note("Користувача збережено.");
  }
  async function archive() {
    await request(`/api/users/${user.user_id}/archive`, "PUT", { archived: true, expected_version: user.version });
    await reload(); note("Користувача переміщено до архіву. Доступ відкликано.");
  }
  async function unlink(identity) {
    await request(tsPath(identity.tailscale_id), "PUT", { user_id: null, expected_version: identity.version });
    await refresh(TS); note("Профіль Tailscale від’єднано.");
  }
  const phones = devices.length ? devices : (user.devices || []).map(d => ({ id: d.id, name: "Android", platform: "назва поки недоступна" }));
  const name = user.name || user.user_id;
  return html`<div class=${`user-row${draft.enabled ? "" : " off"}${dirty ? " dirty" : ""}`} data-user=${user.user_id}>
    <label class="switch user-access" title="Доступ до Radio 345">
      <input type="checkbox" role="switch" checked=${draft.enabled} aria-label=${`Доступ до Radio 345 для ${name}`}
        onChange=${e => set({ enabled: e.currentTarget.checked })} />${draft.enabled ? "Доступ" : "Вимкнено"}</label>
    <div class="user-who">
      <input type="text" class="user-name" maxlength="80" value=${draft.display_name} placeholder=${user.telegram_name || name}
        title="Назва в Radio 345; порожньо — ім’я з Telegram" aria-label=${`Назва для ${name}`} onInput=${e => set({ display_name: e.currentTarget.value })} />
      <span class="muted small">${user.username && user.telegram_name ? `@${user.username} · ` : ""}${user.user_id}</span>
      ${phones.map(p => html`<span key=${p.id} class="muted small">📱 ${p.name} · ${p.platform}</span>`)}
      ${identities.map(i => html`<span key=${i.tailscale_id} class="user-ts small" title="Мережева прив’язка Tailscale">${i.login}
        <${ActionButton} class="ghost user-ts-x" title="Від’єднати профіль Tailscale" aria-label=${`Від’єднати профіль Tailscale ${i.login}`}
          onClick=${() => unlink(i)}>×</${ActionButton}></span>`)}
    </div>
    <${RoleSelect} label=${`Роль для ${name}`} value=${draft.role} onChange=${role => set({ role })} />
    <${ModeSelect} label=${`Сповіщення для ${name}`} role=${draft.role} value=${draft.notify_mode} onChange=${notify_mode => set({ notify_mode })} />
    <label class="switch" title="Дозвіл слухати на прив’язаних пристроях; власні пристрої адміністратора Tailscale мають окремий довірений доступ">
      <input type="checkbox" checked=${draft.android_listen} onChange=${e => set({ android_listen: e.currentTarget.checked })} />Ефір</label>
    <select aria-label=${`Передача для ${name}`} value=${draft.radio_transmit} onChange=${e => set({ radio_transmit: e.currentTarget.value })}>
      ${TRANSMIT.map(([k, v]) => html`<option key=${k} value=${k}>${v}</option>`)}</select>
    <div class="user-actions">
      ${demote ? html`<${ArmedButton} class="needs-save" question="Забрати доступ адміністратора? Ще раз" onConfirm=${save}>Зберегти</${ArmedButton}>`
        : html`<${ActionButton} class=${dirty ? "needs-save" : ""} disabled=${!dirty} busyText="Зберігаю…" onClick=${save}>Зберегти</${ActionButton}>`}
      <${ArmedButton} class="ghost user-remove" question="Прибрати? Ще раз" title="Прибрати до архіву й відкликати доступ" onConfirm=${archive}>Прибрати</${ArmedButton}>
    </div>
  </div>`;
}

function AddUser({ reload }) {
  const [id, setId] = useState(""), [name, setName] = useState(""), [role, setRole] = useState("editor"), [mode, setMode] = useState("commands");
  async function add() {
    const value = id.trim();
    if (!/^[1-9][0-9]{0,18}$/.test(value)) throw new Error("Telegram ID — лише цифри");
    await request(`/api/users/${value}`, "PUT", { role, enabled: true, display_name: name, notify_mode: mode, expected_version: null });
    setId(""); setName(""); await reload(); note(`Доступ для ${value} надано.`);
  }
  return html`<form id="user-add" class="user-add" onSubmit=${e => e.preventDefault()}>
    <b class="small">Новий користувач</b>
    <input type="text" inputmode="numeric" placeholder="Telegram ID" aria-label="Telegram ID нового користувача" value=${id} onInput=${e => setId(e.currentTarget.value)} />
    <input type="text" maxlength="80" placeholder="ім’я (необов’язково)" aria-label="Ім’я нового користувача" value=${name} onInput=${e => setName(e.currentTarget.value)} />
    <${RoleSelect} label="Роль нового користувача" value=${role} onChange=${r => { setRole(r); if (mode === "all" && r !== "admin") setMode("commands"); }} />
    <${ModeSelect} label="Сповіщення нового користувача" role=${role} value=${mode} onChange=${setMode} />
    <${ActionButton} disabled=${!id.trim()} busyText="Додаю…" onClick=${add}>Надати доступ</${ActionButton}>
  </form>`;
}

function Listeners({ data }) {
  if (!data) return null;
  const people = new Set(data.items.map(p => p.user_id).filter(Boolean));
  return html`<div class="user-listeners small">
    <b>Зараз слухають</b>
    ${!data.available ? html`<span class="muted">немає свіжих даних про аудіоз’єднання</span>`
      : !data.items.length ? html`<span class="muted">нікого</span>`
      : html`<span class="muted">${people.size} · пристроїв ${data.items.length}</span>
        ${data.items.map((p, i) => html`<span key=${i} class="chip ok" title=${p.channels.includes("live") ? "наживо" : "відібрані фрази"}>
          ${p.user_name} · ${p.name} · з ${clock(p.started_at)} (${ago(p.duration_s)})</span>`)}`}
  </div>`;
}

function Unlinked({ list, accounts, archived }) {
  const [pick, setPick] = useState({});
  if (!list.length) return null;
  const run = async (path, body, text) => { await request(path, "PUT", body); await refresh(TS); note(text); };
  return html`<div id="tailscale-users" class="panel user-ts-panel">
    <h3>${archived ? "Архів профілів Tailscale" : "Неприв’язані профілі Tailscale"}</h3>
    ${list.map(i => html`<div key=${i.tailscale_id} class="user-ts-row">
      <div class="user-who"><b>${i.name || i.login}</b>
        ${i.name && i.name !== i.login && html`<span class="muted small">${i.login}</span>`}
        ${!i.visible && html`<span class="muted small">поза поточним списком Tailscale</span>`}</div>
      ${!archived && (i.owner ? html`<span class="muted small">Власник</span>`
        : html`<${ActionButton} class="ghost" disabled=${!i.visible && !i.listen}
            onClick=${() => run(tsPath(i.tailscale_id, "/listen"), { enabled: !i.listen, expected_version: i.listen_version },
              i.listen ? "Доступ до ефіру відкликано." : "Доступ до ефіру дозволено.")}>${i.listen ? "Відкликати ефір" : "Дозволити ефір"}</${ActionButton}>`)}
      ${!archived && html`<select aria-label=${`Користувач Radio 345 для ${i.login}`} value=${pick[i.tailscale_id] || ""}
          onChange=${e => setPick({ ...pick, [i.tailscale_id]: e.currentTarget.value })}>
          <option value="">Без зв’язку</option>
          ${accounts.map(u => html`<option key=${u.user_id} value=${u.user_id}>${u.name} · ${u.user_id}</option>`)}</select>
        <${ActionButton} disabled=${!pick[i.tailscale_id]}
          onClick=${() => run(tsPath(i.tailscale_id), { user_id: pick[i.tailscale_id], expected_version: i.version }, "Зв’язок Tailscale збережено.")}>Зберегти зв’язок</${ActionButton}>`}
      ${archived ? html`<${ActionButton} class="ghost" onClick=${() => run(tsPath(i.tailscale_id, "/archive"),
          { archived: false, expected_version: i.listen_version }, "Профіль відновлено. Ефір можна дозволити окремо.")}>Відновити</${ActionButton}>`
        : !i.owner && html`<${ArmedButton} question="Прибрати й відкликати ефір? Ще раз" onConfirm=${() => run(tsPath(i.tailscale_id, "/archive"),
          { archived: true, expected_version: i.listen_version }, "Профіль прибрано з панелі. Доступ відкликано.")}>Прибрати з панелі</${ArmedButton}>`}
    </div>`)}
  </div>`;
}

export default function Users() {
  const [archived, setArchived] = useState(false);
  const path = archived ? "/api/users?archived=true" : "/api/users";
  const users = useResource(path, 30000), ts = useResource(TS, 60000), listeners = useResource(LISTENERS, 15000);
  const data = users.data.value, tsData = ts.data.value, live = listeners.data.value;
  const reload = () => refresh(path);
  if (!data) return html`<p class="muted">${users.error.value ? users.error.value.message || "Не вдалося завантажити користувачів." : "Завантаження…"}</p>`;
  const identities = tsData?.items || [];
  const byUser = id => identities.filter(i => i.user_id === id);
  const devices = id => (live?.devices || []).filter(p => p.user_id === id);
  const unlinked = identities.filter(i => !i.user_id && Boolean(i.archived) === archived);
  async function restore(u) {
    await request(`/api/users/${u.user_id}/archive`, "PUT", { archived: false, expected_version: u.version });
    await reload(); note("Користувача відновлено. Доступ можна ввімкнути у списку.");
  }
  return html`<div class="users-page">
    ${!archived && html`<${AddUser} reload=${reload} />`}
    <div class="users-bar">
      ${archived ? html`<b class="small">Архів користувачів</b>` : html`<${Listeners} data=${live} />`}
      <label class="switch users-archived"><input type="checkbox" checked=${archived} onChange=${e => setArchived(e.currentTarget.checked)} />Архів</label>
    </div>
    ${tsData && !tsData.available && html`<p class="muted small">Tailscale недоступний. Показано збережені профілі.</p>`}
    <div class="panel users-list">
      ${!data.items.length && html`<p class="muted">${archived ? "Архів користувачів порожній." : "Користувачів ще немає. Додайте першого за Telegram ID вище."}</p>`}
      ${archived ? data.items.map(u => html`<div key=${u.user_id} class="user-row archived">
          <div class="user-who"><b>${u.name}</b><span class="muted small">${u.user_id}</span>
            ${byUser(u.user_id).map(i => html`<span key=${i.tailscale_id} class="user-ts small">${i.login}</span>`)}</div>
          <${ActionButton} class="ghost" onClick=${() => restore(u)}>Відновити</${ActionButton}></div>`)
        : data.items.map(u => html`<${UserRow} key=${u.user_id} user=${u} identities=${byUser(u.user_id)} devices=${devices(u.user_id)} reload=${reload} />`)}
    </div>
    <${Unlinked} list=${unlinked} accounts=${archived ? [] : data.items} archived=${archived} />
    <p class="muted small users-help">Спостерігач бачить лише стан приймача. Редактор виправляє фрази в Mini App. Адміністратор ще й ставить приймач
      на паузу та отримує службові повідомлення. Режим сповіщень кожен може змінити й сам у Mini App; «усі фрази» — лише для адміністратора.
      Останнього активного адміністратора вимкнути не можна.</p>
  </div>`;
}
