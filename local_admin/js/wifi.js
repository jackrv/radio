// «Система → Мережа»: збережені мережі Wi-Fi і нова мережа на потім (/api/setup/wifi).
// Нова мережа лише запам'ятовується: Pi перейде на неї сама, коли поточна зникне.
import { html, useState } from "./lib.js";
import { request } from "./api.js";
import { put, useResource } from "./store.js";
import { ActionButton, ArmedButton, Chip } from "./ui.js";

const PATH = "/api/setup/wifi";

export function WifiSettings() {
  const res = useResource(PATH, 30000);
  const w = res.data.value;
  const [ssid, setSsid] = useState("");
  const [password, setPassword] = useState("");
  if (!w) return html`<p class="muted small">${res.error.value ? res.error.value.message : "Завантаження…"}</p>`;
  if (!w.available) return html`<p class="muted small">Мережею цього пристрою керує система.</p>`;
  const known = new Set(w.saved.map(r => r.name));
  const nearby = w.visible.filter(n => !known.has(n.ssid));
  const save = async () => {
    const r = await request(PATH, "POST", { ssid: ssid.trim(), password });
    setSsid(""); setPassword("");
    put(PATH, { ...w, saved: r.saved });
  };
  const remove = name => async () => {
    const r = await request(`${PATH}/${encodeURIComponent(name)}`, "DELETE");
    put(PATH, { ...w, saved: r.saved });
  };
  return html`<div class="wifi-settings">
    <ul class="wifi-list">${w.saved.map(r => html`<li key=${r.name}>
      <b>${r.name}</b>
      ${r.active ? html`<${Chip} tone="ok">зараз<//>`
        : html`<${ArmedButton} class="link-button" question="Забути мережу?" onConfirm=${remove(r.name)}>забути<//>`}
    </li>`)}</ul>
    <p class="muted small">Перед переїздом додайте мережу нового місця: Pi запам'ятає її й під'єднається сама, коли поточна зникне.
      Без жодної знайомої мережі Pi піднімає точку <b>Radio345-Setup</b>.</p>
    <div class="stat-row" style="align-items:center">
      <input type="text" list="wifi-nearby" style="flex:1;min-width:0" placeholder="Назва мережі" autocomplete="off" spellcheck="false"
        value=${ssid} onInput=${e => setSsid(e.currentTarget.value)} />
      <datalist id="wifi-nearby">${nearby.map(n => html`<option value=${n.ssid}>${n.signal}%${n.secure ? "" : " · відкрита"}</option>`)}</datalist>
      <input type="password" style="flex:1;min-width:0" placeholder="Пароль (порожньо — відкрита)" autocomplete="new-password"
        value=${password} onInput=${e => setPassword(e.currentTarget.value)} />
      <${ActionButton} class="ghost" busyText="Зберігаю…" disabled=${!ssid.trim()} onClick=${save}>Додати<//>
    </div>
  </div>`;
}
