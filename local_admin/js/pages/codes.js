// «Розпізнавання → Коди доби»: коди обраної доби й постійні коди, останні дні карточками «як на папірці».
// Чернетки кожної доби й постійних живуть до збереження; збережене одразу бачать архів і «Огляд».
import { html, useEffect, useRef, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { Pending, note } from "../ui.js";

const PATH = "/api/daily-codes";
const split = text => [...new Set(String(text).split(/[,;\n]/).map(v => v.trim()).filter(Boolean))];
const shift = (day, n) => { const d = new Date(`${day}T12:00:00`); d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const short = day => `${day.slice(8, 10)}.${day.slice(5, 7)}`;

// Поле кодів: текст через кому + плашки (× прибирає з чернетки), «Зберегти» поруч.
function CodesField({ id, label, value, saved, placeholder, onInput, onSave, inputRef, children }) {
  const [busy, setBusy] = useState(false);
  const codes = split(value), dirty = split(saved).join(",") !== codes.join(",");
  async function save() { setBusy(true); try { await onSave(value); } finally { setBusy(false); } }
  return html`<div class="codes-line">
    <label class="codes-label" for=${id}>${label}</label>
    <div class="codes-entry">
      <input id=${id} ref=${inputRef} value=${value} placeholder=${placeholder} maxlength="500" autocomplete="off" inputmode="numeric"
        onInput=${e => onInput(e.currentTarget.value)} onKeyDown=${e => { if (e.key === "Enter" && dirty) save(); }} />
      ${codes.length > 0 && html`<div class="code-chips">${codes.map(code => html`<button type="button" key=${code} class="ghost code-chip"
        title="Прибрати з чернетки; діє лише після збереження" onClick=${() => onInput(codes.filter(c => c !== code).join(", "))}>${code} ×</button>`)}</div>`}
    </div>
    ${children}
    <button type="button" class=${dirty ? "needs-save" : ""} disabled=${!dirty || busy} onClick=${save}>${busy ? "Зберігаю…" : "Зберегти"}</button>
  </div>`;
}

export default function Codes({ active }) {
  const data = useResource(PATH, 300000).data.value;
  const [day, setDay] = useState(null);
  const [drafts, setDrafts] = useState({});   // день → текст
  const [permanent, setPermanent] = useState(null);
  const [error, setError] = useState("");
  const input = useRef(null);
  const today = data?.today;
  const current = day || today;
  const byDay = Object.fromEntries((data?.items || []).map(i => [i.day, i]));
  // Відкрили сторінку, а кодів на сьогодні немає — курсор одразу в полі.
  useEffect(() => { if (active && data && !day && !byDay[today]?.codes?.length) input.current?.focus({ preventScroll: true }); }, [active, Boolean(data)]);
  if (!data) return html`<${Pending} path=${PATH} />`;

  const savedDay = (byDay[current]?.codes || []).join(", ");
  const value = drafts[current] ?? savedDay;
  const hour = String(data.change_hour ?? 20).padStart(2, "0");
  const after = async () => { setError(""); await Promise.all([refresh(PATH), refresh("/api/workdesk").catch(() => {})]); };
  async function saveDay(text) {
    try {
      await request(`${PATH}/${current}`, "PUT", { codes: text });
      setDrafts(d => { const next = { ...d }; delete next[current]; return next; });
      await after();
      note(`Коди доби ${short(current)} збережено.`);
    } catch (e) { setError(e.message); }
  }
  async function savePermanent(text) {
    try {
      await request(`${PATH}/permanent`, "PUT", { codes: text });
      setPermanent(null);
      await after();
      note("Постійні коди збережено.");
    } catch (e) { setError(e.message); }
  }
  const go = n => setDay(shift(current, n));
  return html`<div class="codes-page">
    <article class="panel codes-panel">
      <${CodesField} id="codes-input" inputRef=${input} label=${html`Коди доби <b>${short(current)}</b>${current === today ? " · сьогодні" : ""}`}
        value=${value} saved=${savedDay} placeholder="48 62" onInput=${v => setDrafts(d => ({ ...d, [current]: v }))} onSave=${saveDay}>
        <span class="codes-day">
          <button type="button" class="ghost small-button" aria-label="Попередня доба" onClick=${() => go(-1)}>‹</button>
          <input type="date" value=${current} aria-label="Доба кодів" onChange=${e => e.currentTarget.value && setDay(e.currentTarget.value)} />
          <button type="button" class="ghost small-button" aria-label="Наступна доба" onClick=${() => go(1)}>›</button>
          ${current !== today && html`<button type="button" class="link-button small" onClick=${() => setDay(null)}>сьогодні</button>`}
        </span>
      <//>
      <p class="muted small codes-period" title=${`Межа доби — ${hour}:00 за місцевим часом (DAILY_CODES_CHANGE_HOUR у config.py)`}>
        Діють з ${short(shift(current, -1))} ${hour}:00 до ${short(current)} ${hour}:00</p>
      <${CodesField} id="codes-permanent" label="Постійні" value=${permanent ?? (data.permanent || []).join(", ")} saved=${(data.permanent || []).join(", ")}
        placeholder="31 05, 72 59" onInput=${setPermanent} onSave=${savePermanent} />
      ${error && html`<p class="bad-text small" role="alert">${error}</p>`}
      ${data.items.length ? html`<div class="code-days" aria-label="Останні дні">
          ${data.items.map(item => html`<button type="button" key=${item.day} class=${`code-day${item.day === current ? " on" : ""}${drafts[item.day] !== undefined ? " draft" : ""}`}
            title=${`${short(item.day)}: ${item.codes.join(", ")}\nДіють з ${item.period?.[0] ?? ""} до ${item.period?.[1] ?? ""}`} onClick=${() => setDay(item.day)}>
            <b class="code-day-num">${Number(item.day.slice(8, 10))}</b>
            <span class="code-day-codes">${item.codes.map(code => html`<span key=${code}>${code}</span>`)}</span></button>`)}</div>`
        : html`<p class="muted small">Кодів ще не внесено.</p>`}
      <details class="codes-help"><summary>Що це й як діє</summary><p class="muted small">Цифрові комбінації, які група повторює протягом доби («48 62»).
        Доба кодів — з ${hour}:00 попереднього дня до ${hour}:00 обраного. Постійні коди діють щодня разом із кодами доби. Перевірка тексту
        в архіві й Mini App підкаже «Можливо, 48 62?», якщо пара цифр відрізняється від коду однією цифрою; номер одразу після позивного не чіпається.</p></details>
    </article>
  </div>`;
}
