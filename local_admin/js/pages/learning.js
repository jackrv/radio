// «Розпізнавання → Навчання»: навчені заміни слів «почуте → правильне» зі стану, джерел і дій.
// Фільтри станів — один ряд кнопок із кількістю (замість карток і окремого списку). Конфлікт показує
// конкурентний варіант і його джерела; «Дозволити» конфлікт не усуває.
import { html, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { navigate } from "../router.js";
import { ActionButton, ArmedButton, Chip, Pending, note } from "../ui.js";
import { JobStatus, useServerJob } from "../jobs.js";

const PATH = "/api/learning";
const KEY = "radio345:learning-filter";
const BLOCK_REASONS = { service_word: "службове слово ефіру («прийом», «прийнято»…) — його майже завжди почуто правильно",
  number: "містить число — числа не замінюються", short_word: "закоротке слово", known_name: "почуте — назва зі словника",
  callsign_swap: "один позивний на інший", long_rewrite: "задовга заміна", format: "лише оформлення" };
const QUEUE = ["needs_confirmation", "needs_approval", "conflict"];
const KIND = { callsign: "позивний", word: "слово", blocked: "—" };
const FILTERS = [["queue", "Черга"], ["needs_confirmation", "Чекають підтвердження"], ["needs_approval", "Чекають дозволу"],
  ["conflict", "Конфлікти"], ["applies", "Діють"], ["other", "Вимкнені й заборонені"], ["all", "Усі"]];
const matches = (filter, item) => filter === "all" || (filter === "queue" ? QUEUE.includes(item.state)
  : filter === "other" ? ["disabled", "blocked"].includes(item.state) : item.state === filter);

function state(item, need) {
  switch (item.state) {
    case "applies": return ["ok", "Діє в розпізнаванні"];
    case "needs_confirmation": {
      const left = need - item.confirmations;
      const tail = item.kind === "word" ? (item.approved ? " · дозвіл уже є" : " · і дозвіл") : "";
      return ["warn", `Ще ${left} ${left === 1 ? "однакова правка" : "однакові правки"}${tail}`];
    }
    case "needs_approval": return ["warn", "Чекає вашого дозволу"];
    case "conflict": return ["bad", "Те саме слово виправлено інакше в іншій правці"];
    case "disabled": return ["", "Вимкнено"];
    default: return ["", `Не застосовується: ${BLOCK_REASONS[item.blocked_reason] || item.blocked_reason || "заборонено перевіркою"}`];
  }
}

function Sources({ list }) {
  if (!list?.length) return "—";
  return list.map((source, i) => {
    const event = /^db:(\d+)$/.exec(source), archive = /^archive:([0-9a-f]{32})$/.exec(source);
    const sep = i ? ", " : "";
    if (event) return html`${sep}<button type="button" class="link-button small" title="Знайти запис в архіві"
      onClick=${() => navigate("recordings", { params: { q: `№${event[1]}` } })}>№${event[1]}</button>`;
    if (archive) return html`${sep}<button type="button" class="link-button small mono" title="Відкрити запис в архіві"
      onClick=${() => navigate("recordings", { params: { q: archive[1] } })}>${archive[1].slice(0, 8)}</button>`;
    return html`${sep}<span class="muted">фраза Telegram</span>`;
  });
}

// Ті самі конкуренти, що блокують правило на сервері, навіть якщо фільтр їх сховав.
const alternativesOf = (item, items) => items.filter(o => o.original === item.original && o.corrected !== item.corrected
  && o.confirmations > 0 && o.status !== "disabled" && o.state !== "disabled");

export default function Learning({ params }) {
  const data = useResource(PATH, 60000).data.value;
  const [filter, setFilter] = useState(() => params.filter || (() => { try { return localStorage.getItem(KEY); } catch (_) { return null; } })() || "queue");
  const [query, setQuery] = useState("");
  useEffect(() => { if (params.filter) setFilter(params.filter); }, [params.filter]);
  const pick = (value, q = query) => { setFilter(value); setQuery(q); try { localStorage.setItem(KEY, value); } catch (_) { /* сесія */ } };
  const learn = useServerJob({ kind: "archive_learning", start: () => request(`${PATH}/archive`, "POST"), onDone: () => refresh(PATH) });
  if (!data) return html`<${Pending} path=${PATH} lines=${5} />`;
  const need = data.min_confirmations, items = data.items || [];
  const q = query.trim().toLocaleLowerCase("uk");
  const shown = items.filter(item => matches(filter, item) && (!q || `${item.original} ${item.corrected}`.toLocaleLowerCase("uk").includes(q)));
  const count = value => items.filter(item => matches(value, item)).length;
  async function change(item, path, body) {
    try { await request(`${PATH}/${item.id}${path}`, "PUT", { ...body, expected_version: item.version }); await refresh(PATH); }
    catch (error) { note(error.message); }
  }
  const r = learn.job?.status === "done" ? learn.job.result : null;
  return html`<div class="learning-page">
    <div class="learning-bar">
      <div class="list-picker" role="tablist">${FILTERS.map(([value, title]) => {
        const n = count(value), tone = value === "conflict" && n ? " bad" : ["needs_approval", "queue"].includes(value) && n ? " warn" : "";
        return html`<button type="button" key=${value} role="tab" aria-selected=${filter === value} class=${`nav-chip${filter === value ? " on" : ""}${tone}`}
          onClick=${() => pick(value)}>${title} <b>${n}</b></button>`; })}</div>
      <div class="list-tools">
        <input type="search" class="list-search" placeholder="Знайти почуте або правильне слово" aria-label="Пошук навчених замін"
          value=${query} onInput=${e => setQuery(e.currentTarget.value)} />
        <span class="muted small learning-note">Діє ${data.counts?.applies || 0} з ${data.total} · потрібно ${need} незалежні правки</span>
        <${ArmedButton} class="ghost small-button" question="Навчити за всіма еталонами? Ще раз" disabled=${learn.active} onConfirm=${learn.run}>
          ${learn.active ? "Навчаю…" : "Навчити за збереженою розміткою"}<//>
      </div>
      <${JobStatus} task=${learn} done=${r && html`<p class="small">Синхронізовано ${r.synced}; помилок ${r.failed}. Резервна копія: ${r.backup}.
        Кількість пар не означає кількість увімкнених правил.</p>`} />
    </div>
    <div class="panel learning-table">
      <table class="compact">
        <thead><tr><th>Почуте → правильне</th><th>Тип</th><th class="num">Правок</th><th>Стан</th><th>Звідки</th><th></th></tr></thead>
        <tbody>
          ${!shown.length && html`<tr><td colspan="6" class="muted">${q ? "За цим пошуком замін немає. Спробуйте інше слово або інший стан."
            : data.total ? "У цьому стані замін немає. Оберіть інший стан або «Усі»."
            : "Ще немає навчених замін. Виправте мовленнєвий запис в архіві чи Mini App — пари слів з’являться тут."}</td></tr>`}
          ${shown.map(item => {
            const alternatives = alternativesOf(item, items), [tone, text] = state(item, need);
            const canApprove = item.kind === "word" && item.state !== "disabled" && (item.approved || (!alternatives.length && item.state !== "conflict"));
            return html`<tr key=${item.id}>
              <td><b>${item.original}</b> → <b>${item.corrected}</b></td>
              <td class="muted">${KIND[item.kind] || item.kind}</td>
              <td class="num">${item.confirmations} з ${need}</td>
              <td><${Chip} tone=${tone}>${text}<//>
                ${alternatives.length > 0 && !["disabled", "blocked"].includes(item.state) && html`<div class="learning-conflict">
                  <span class="small">Інший варіант у збереженій розмітці:</span>
                  ${alternatives.map(o => html`<div key=${o.id} class="small"><b>${o.original} → ${o.corrected}</b>
                    <span class="muted"> · правок ${o.confirmations} · </span><${Sources} list=${o.sources} /></div>`)}
                  <span class="muted small">Обидва правильні — нічого не змінюйте; помилка в джерелі — виправте запис.
                    <button type="button" class="link-button small" onClick=${() => pick("all", item.original)}>Усі варіанти</button></span>
                </div>`}</td>
              <td class="small"><${Sources} list=${item.sources} /></td>
              <td class="nowrap">
                ${canApprove && html`<${ActionButton} class=${item.approved ? "ghost small-button" : "small-button"} title=${item.approved ? "Заміна перестане діяти" : "Заміна діятиме, коли набере потрібні підтвердження"}
                  onClick=${() => change(item, "/approval", { approved: !item.approved })}>${item.approved ? "Зняти дозвіл" : "Дозволити"}<//>`}
                ${item.kind !== "blocked" && html`<${ActionButton} class="ghost small-button" onClick=${() => change(item, "", { disabled: item.state !== "disabled" })}>
                  ${item.state === "disabled" ? "Увімкнути" : "Вимкнути"}<//>`}
              </td>
            </tr>`; })}
        </tbody>
      </table>
    </div>
    <details class="learning-help"><summary class="muted small">Як це працює</summary><p class="muted small">Кожна правка тексту (у Mini App чи еталоном в архіві)
      порівнюється з почутим, і пари слів «почуте → правильне» стають кандидатами в заміни. Заміна діє лише після ${need} однакових правок у різних фразах;
      повторне збереження тієї самої фрази не додає голосу. Заміна звичайного слова потребує ще й вашого дозволу. Позивний виправляється лише перед номером
      із його словника. Номери й назви зі словників правилами не змінюються. Whisper і Qwen від цього не перенавчаються: заміни застосовуються до їхнього тексту.</p></details>
  </div>`;
}
