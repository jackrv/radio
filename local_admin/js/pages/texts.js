// «Розпізнавання → Фільтри тексту»: чорний список, шум, аліаси, шаблони, підказка Whisper. Один список на екрані,
// чернетки кожного живуть до «Зберегти»; праворуч — перевірка на ваших еталонах і кандидати з архіву.
// Пропозиції (з «Огляду», звіту впливу) лише вставляються видимою чернеткою — зберігає власник.
import { html, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { navigate } from "../router.js";
import { handoff } from "../labels.js";
import { ActionButton, Pending, note } from "../ui.js";
import { JobButton, JobStatus, useServerJob } from "../jobs.js";
import { ListEditor, ListPicker } from "../lists/editor.js";
import { PHRASE_SLOTS, ROLE_SLOTS, buildRows, draftOptions, fromLines, highlightExistingListLines, insertListLines, rowsDirty, toLines, withoutImpactRule } from "../lists/lines.js";

const PATH = "/api/text-lists";
const KEY = "radio345:text-list";
export const TEXT_LISTS = {
  blacklist: ["Фрази-галюцинації", "Відкидається лише фраза, що повністю збігається з рядком (регістр і пунктуація не важливі). Наприклад: «дякую за перегляд»."],
  short_garbage: ["Короткий шум", "Короткі хибні фрагменти. Відкидаються, лише якщо у фразі немає позивних, команд і слів спостереження."],
  aliases: ["Аліаси тексту", "Формат «правильне: варіант, варіант». Варіант замінюється на правильне написання перед пошуком позивних і команд, наприклад «злата: зла та, злото»."],
  callsign_aliases: ["Аліаси позивних", "Формат «позивний: почутий варіант». Для позивного з номерами діє лише перед дозволеним номером; для позивного без номера — на саме слово. Позивний має бути у словнику."],
  phrase_patterns: ["Шаблони фраз", "Шаблон цілої передачі: «{П}, {П}, я {П}, перевірка звʼязку, прийом». {П} — позивний (слово й необов’язковий номер), {Ч} — число чи код, {К} — команда зі словника. Фраза (між . ! ? ; /), що повністю відповідає шаблону, пишеться як у шаблоні: схожі слова виправляються, слово на місці позивного стає позивним зі словника, лише якщо почутий номер є в його словнику (без номера — лише майже точний збіг). Нічого не додається й не прибирається, числа не змінюються, назви зі словників і правильно почуті «прийом / прийнято / прийняв» не переписуються. Новий шаблон додається вимкненим: увімкніть, перевірте на еталонах і збережіть, якщо гірше — 0."],
  role_patterns: ["Шаблони ролей", "Хто в передачі «кому», а хто «від». Діє перший шаблон згори, що описує всю передачу; новий рядок додається вгору. Якщо не підійшов жоден — усі позивні вважаються «кому». Місця: {Кому} — адресат (той самий позивний двічі підряд — теж одне місце), {Від} — відправник, {Від№} — відправник лише з номером, {Ч} — цифри, що не є номером позивного, «…» — будь-які слова й числа (позивні — лише ті, що вже на місцях шаблону), «*» — будь-що, позивні там без ролі, {Кому…} — будь-що, усі позивні там «кому». Решта — слова, як їх кажуть: «{Від}, посилку не отримав, …». «…», «*» і {Кому…} доходять лише до першого наступного слова: у «{Кому…} я … {Від} *» важить перше «я». Той самий позивний не буває і «кому», і «від». Текст шаблони не змінюють. Перевірка — на записах, де ви розмітили «кому / від»."],
  service_words: ["Службові слова", "Слова ефіру, які майже завжди чути правильно: «прийом, я, на, чую». Шаблони й навчені правила їх не переписують, у тексті вони з малої літери, а почуте службове слово не пропонується як варіант позивного. У рядку — кілька слів через кому; назви зі словників сюди не можна."],
  phrase_templates: ["Шаблони зворотів", "М’які шаблони: якщо почуте схоже на оборот із цього списку, воно пишеться як в обороті («посилку отримаф» → «посилку отримав»). Кожне слово має бути схожим, однослівні — лише в кінці фрази. Числа шаблони не змінюють, назви зі словників і форми звертання захищені. Окрім цього списку діють вбудовані правила: позивний перед номером пишеться як у словнику, якщо номер є в словнику; «на 109» на місці позивного, що починається на «на…», → позивний 109, лише з номером зі словника; зациклення одного слова скорочується до двох, крім «прийом»."],
  whisper_prompt: ["Підказка Whisper", "Лише для лабораторії (large-v3): фрази на початку підказки, по одній у рядку, так, як їх вимовляють: «дощ 42 42». Приймач (tiny) бере в підказку тільки коди доби."],
};
const EVALUATED = ["phrase_templates", "phrase_patterns", "role_patterns", "service_words", "callsign_aliases", "aliases", "blacklist", "short_garbage"];

const ran = new Set();   // автозапуск після вставки — один раз, не при кожному поверненні до списку
// ---------- Перевірка на еталонах: повтор текстової обробки без збереження й без зупинки приймача ----------
function Evaluation({ type, entries, autorun }) {
  const task = useServerJob({ kind: "evaluate", listType: type, start: () => request(`${PATH}/${type}/evaluate`, "PUT", { entries }) });
  useEffect(() => { if (autorun && !ran.has(autorun)) { ran.add(autorun); task.run(); } }, [autorun]);
  const r = task.job?.status === "done" ? task.job.result : null;
  const open = id => navigate("recordings", { params: { q: id.slice(0, 8) } });
  return html`<section class="list-eval" aria-label="Перевірка на еталонах">
    <${JobButton} task=${task} class="ghost small-button" title="Як змінився б текст розмічених записів із цим списком (нічого не зберігається)">Перевірити на моїх еталонах<//>
    <${JobStatus} task=${task} done=${r && (r.roles ? html`
      <p class=${`small eval-sum ${r.worse ? "bad-text" : r.better ? "ok-text" : ""}`}><b>${r.changed ? `Змінилися ролі у ${r.changed} — краще ${r.better}, гірше ${r.worse}` : "Ролі ніде не змінилися"}</b></p>
      <p class="muted small">Розмічено ролей ${r.records} · «кому» як у розмітці ${r.before.recipient} → ${r.after.recipient} · «від» ${r.before.sender} → ${r.after.sender}</p>
      ${r.examples.map(c => html`<div key=${c.id} class=${`eval-item ${c.delta > 0 ? "bad" : c.delta < 0 ? "ok" : ""}`}>
        <button type="button" class="link-button small mono" onClick=${() => open(c.id)}>${c.id.slice(0, 8)}</button>
        <span class="small">${c.delta > 0 ? " гірше" : c.delta < 0 ? " краще" : " так само"}</span>
        <div class="small">${c.reference}</div><div class="small">було: ${c.before}</div><div class="small">стало: ${c.after}</div>
        <div class="small muted">розмітка: ${c.labelled}${c.matched_patterns.length ? ` · шаблон: ${c.matched_patterns[0]}` : ""}</div>
      </div>`)}` : html`
      <p class=${`small eval-sum ${r.worse ? "bad-text" : r.better ? "ok-text" : ""}`}><b>${r.changed ? `Змінилося фраз: ${r.changed} — краще ${r.better}, гірше ${r.worse}` : "Жодна фраза не змінилася"}</b></p>
      <p class="muted small">Мовлення ${r.records} · без мовлення ${r.before.non_speech_records || 0} · без правок ${r.before.no_edits} → ${r.after.no_edits} ·
        пропущено ${r.before.missed} → ${r.after.missed} · хибний текст ${r.before.false_text} → ${r.after.false_text}</p>
      ${r.examples.map(c => html`<div key=${c.id} class=${`eval-item ${c.delta > 0 ? "bad" : c.delta < 0 ? "ok" : ""}`}>
        <button type="button" class="link-button small mono" onClick=${() => open(c.id)}>${c.id.slice(0, 8)}</button>
        <span class="small">${c.delta > 0 ? ` гірше на ${c.delta} сл.` : c.delta < 0 ? ` краще на ${-c.delta} сл.` : " так само"}</span>
        <div class="small">було: ${c.before}</div><div class="small">стало: ${c.after}</div><div class="small muted">еталон: ${c.reference}</div>
        ${c.matched_patterns?.length > 0 && html`<div class="small muted">Збіг шаблону: ${c.matched_patterns.join(" · ")}</div>`}
      </div>`)}`)} />
  </section>`;
}

// ---------- Кандидати з архіву (додає лише власник) ----------
const ALIAS_FLAGS = { already_added: "вже додано", already_matched: "нечіткий пошук уже ловить", dictionary_word: "словникове слово — не можна",
  function_word: "службове або коротке слово — небезпечно", ambiguous: "веде до різних позивних", number_unknown: "номера немає у словнику",
  other_dictionary: "є в іншому словнику — діятиме лише перед номерами позивного", no_number: "позивний без номера — діятиме на кожне це слово" };
const NOISE_FLAGS = { already_added: "вже у списках", has_number: "є число — може бути повідомленням", dictionary_word: "словникове ім’я — не можна",
  near_name: "схоже на назву зі словника — ризиковано", in_speech: "трапляється в справжньому мовленні" };
const LABEL_NAMES = { noise: "без мовлення", room: "без мовлення", notification: "сигнал" };

function Candidates({ type, onAdd }) {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  const alias = type === "callsign_aliases";
  async function toggle() {
    if (open) { setOpen(false); return; }
    setOpen(true); setData(null);
    try { setData(await request(alias ? `${PATH}/callsign-alias-candidates` : `${PATH}/noise-candidates`)); }
    catch (error) { setOpen(false); note(error.message); }
  }
  const items = data ? (alias ? data.items : data.items.filter(i => i.list === type)) : [];
  const flags = (list, names) => list.map(f => html`<span key=${f} class="chip">${names[f] || f}</span>`);
  return html`<section class="list-cand">
    <button type="button" class="ghost small-button" onClick=${toggle}>${open ? "Сховати кандидатів" : "Кандидати з архіву"}</button>
    ${open && (!data ? html`<p class="muted small">Перевіряю розмічені записи…</p>`
      : !items.length ? html`<p class="muted small">Розмічених записів: ${data.records}. Кандидатів немає.</p>`
      : html`<p class="muted small">${alias ? `З ${data.records} розмічених: слово Whisper перед тим самим номером, що й позивний у правильному тексті. Додавайте лише варіанти, що не можуть бути звичайним словом.`
          : "Тексти Whisper, що повторюються на записах «Без мовлення». До трьох слів — у «Короткий шум», довші — у «Фрази-галюцинації»."}</p>
        <div class="table-wrap"><table class="compact"><thead><tr>${(alias ? ["Почуто", "Позивний", "Разів", "Схожість", ""] : ["Текст", "Разів", "До тексту", ""]).map(h => html`<th>${h}</th>`)}</tr></thead>
          <tbody>${items.map(c => html`<tr key=${alias ? `${c.heard}:${c.callsign}` : c.text}>
            ${alias ? html`<td>${c.heard}</td><td>${c.callsign}</td><td class="num">${c.count}</td><td class="num">${c.similarity}%</td>`
              : html`<td title=${`${c.example || ""}\n${Object.entries(c.labels || {}).map(([k, v]) => `${LABEL_NAMES[k] || k}: ${v}`).join(", ")}`}>${c.text}</td>
                <td class="num">${c.count}</td><td class="num">${c.reached_text}</td>`}
            <td>${c.addable ? html`<${ActionButton} class="ghost small-button" onClick=${() => onAdd(c)}>Додати<//>` : ""}
              ${c.flags?.length > 0 && html`<div class="cand-flags">${flags(c.flags, alias ? ALIAS_FLAGS : NOISE_FLAGS)}</div>`}</td>
          </tr>`)}</tbody></table></div>`)}
  </section>`;
}

export default function Texts({ params, active }) {
  const data = useResource(PATH, 60000).data.value;
  const [type, setType] = useState(() => {
    const t = params.list || (() => { try { return localStorage.getItem(KEY); } catch (_) { return null; } })();
    return TEXT_LISTS[t] ? t : "short_garbage";
  });
  const [drafts, setDrafts] = useState({});   // type → { rows, revision, undo?, reveal?, query?, autorun?, saveLabel?, spotNote? }
  const [errors, setErrors] = useState({});
  useEffect(() => { if (TEXT_LISTS[params.list]) setType(params.list); }, [params.list]);
  const pick = t => { setType(t); try { localStorage.setItem(KEY, t); } catch (_) { /* сесія */ } };
  const currentRows = t => drafts[t]?.rows;
  const textOf = t => (currentRows(t) ? toLines(currentRows(t).map(r => ({ raw_line: r.raw, enabled: r.enabled }))) : toLines(data.lists[t].entries));

  // Пропозиції: вставити рядки, увімкнути шаблони, вимкнути правило зі звіту впливу.
  useEffect(() => {
    const h = handoff.value;
    if (!active || !data || !h || !["list-insert", "enable-patterns", "rule-disable"].includes(h.kind)) return;
    const t = h.list || h.type;
    if (!TEXT_LISTS[t]) return;
    handoff.value = null;
    const saved = data.lists[t].entries, before = currentRows(t) || null;
    pick(t);
    if (h.kind === "enable-patterns") {
      setDrafts(d => ({ ...d, [t]: { rows: buildRows(fromLines(textOf(t)), saved, { enable: h.lines, spotlight: h.lines }), revision: data.revision,
        undo: before, reveal: {}, autorun: Date.now(), spotNote: "Вже увімкнено" } }));
      return;
    }
    if (h.kind === "rule-disable") {
      try {
        const entries = withoutImpactRule(saved, t, h.label);
        setDrafts(d => ({ ...d, [t]: { rows: buildRows(entries, saved), revision: data.revision, undo: before, query: h.label.split(" → ")[0],
          autorun: Date.now(), saveLabel: "Зберегти вимкнення" } }));
        note("Чернетка без вибраного правила. Приймач ще не змінено: спершу перевірка, потім ваше збереження.");
      } catch (error) { note(error.message); }
      return;
    }
    const text = textOf(t);
    const result = h.alreadySaved ? { text, added: 0, highlights: highlightExistingListLines(text, h) } : insertListLines(text, h);
    const options = draftOptions(result.text, result.highlights, h);
    if (!h.alreadySaved && !result.added) note("Запропоновані рядки вже є у списку — нічого не додано.");
    setDrafts(d => ({ ...d, [t]: { rows: buildRows(fromLines(result.text), saved, { spotlight: options.spotlight }), revision: data.revision,
      undo: result.added ? before : undefined, reveal: { selections: options.selections }, autorun: result.added && EVALUATED.includes(t) ? Date.now() : 0,
      spotNote: h.alreadySaved ? "Щойно збережено" : "Вже збережено" } }));
  }, [handoff.value, active, data]);
  useEffect(() => {
    const leave = e => { if (data && Object.entries(drafts).some(([t, d]) => rowsDirty(d.rows, data.lists[t].entries))) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [drafts, data]);

  if (!data) return html`<${Pending} path=${PATH} lines=${5} />`;
  const list = data.lists[type], [title, help] = TEXT_LISTS[type], draft = drafts[type];
  const rows = draft?.rows || buildRows(list.entries, list.entries);
  const setRows = fn => setDrafts(d => {
    const current = d[type]?.rows || rows;   // ті самі ключі, що вже на екрані
    return { ...d, [type]: { ...d[type], rows: typeof fn === "function" ? fn(current) : fn, revision: d[type]?.revision ?? data.revision } };
  });
  const undo = draft?.undo !== undefined ? { label: "Прибрати вставлене", run: () => setDrafts(d => {
    const next = { ...d };
    if (draft.undo) next[type] = { rows: draft.undo, revision: draft.revision }; else delete next[type];
    return next;
  }) } : null;
  async function write(t, entries, revision) {
    const r = await request(`${PATH}/${t}`, "PUT", { entries, expected_revision: revision });
    await refresh(PATH);
    return r;
  }
  async function save(entries) {
    setErrors(e => ({ ...e, [type]: null }));
    try {
      const r = await write(type, entries, draft?.revision ?? data.revision);
      setDrafts(d => { const next = { ...d }; delete next[type]; return next; });
      note(`«${title}» збережено (ревізія ${r.revision}). Приймач застосує зміни за кілька секунд.`);
    } catch (error) { setErrors(e => ({ ...e, [type]: error.message })); }
  }
  // «Додати» з кандидатів зберігає одразу один рядок до збереженого списку (чернетку не чіпає) і показує його.
  async function addCandidate(c) {
    if (draft && rowsDirty(draft.rows, list.entries)) { note("Спершу збережіть або приберіть чернетку цього списку."); return; }
    const raw = type === "callsign_aliases" ? `${c.callsign}: ${c.heard}` : c.text;
    try {
      const r = await write(type, [...list.entries, { raw_line: raw, enabled: true }], data.revision);
      note(`Додано «${raw}» (ревізія ${r.revision}).`);
      handoff.value = { kind: "list-insert", list: type, alreadySaved: true,
        lines: [type === "callsign_aliases" ? { callsign: c.callsign, line: c.heard } : { line: c.text }] };
    } catch (error) { note(error.message); }
  }

  const a = data.applied || {}, live = a.receiver === "listening" || a.receiver === "paused";
  const applied = !live ? "Приймач не працює — списки застосуються під час запуску."
    : a.revision === data.revision ? "Приймач уже використовує цю ревізію." : `Приймач на ревізії ${a.revision ?? "—"}; збережене діє за кілька секунд.`;
  const items = Object.entries(TEXT_LISTS).map(([t, [name]]) => {
    const r = drafts[t]?.rows;
    return [t, name, (r ? r.filter(x => x.enabled && x.raw.trim()) : data.lists[t].entries.filter(e => e.enabled)).length, Boolean(r && rowsDirty(r, data.lists[t].entries))];
  });
  const entries = rows.map(r => ({ raw_line: r.raw.trim(), enabled: r.enabled })).filter(e => e.raw_line);
  return html`<${ListEditor} key=${type} lead=${html`<${ListPicker} items=${items} value=${type} onPick=${pick} />`}
    rows=${rows} setRows=${setRows} baseline=${list.entries} checkPath=${`${PATH}/${type}/check`} initialWarnings=${list.warnings || []}
    addEnabled=${type !== "phrase_patterns"} addFirst=${type === "role_patterns"}
    slots=${type === "role_patterns" ? ROLE_SLOTS : type === "phrase_patterns" ? PHRASE_SLOTS : type === "service_words" ? "words" : null} onSave=${save} saveError=${errors[type]} undo=${undo} reveal=${draft?.reveal}
    query=${draft?.query || ""} saveLabel=${draft?.saveLabel || "Зберегти"} spotNote=${draft?.spotNote}>
    ${EVALUATED.includes(type) ? html`<${Evaluation} key=${type} type=${type} entries=${entries} autorun=${draft?.autorun} />`
      : html`<p class="muted small">Вплив підказки на розпізнавання видно лише з нового аудіопрогону в лабораторії.</p>`}
    ${["callsign_aliases", "blacklist", "short_garbage"].includes(type) && html`<${Candidates} key=${`c-${type}`} type=${type} onAdd=${addCandidate} />`}
    ${type === "aliases" && !list.entries.length && html`<p class="muted small">Це ручні глобальні заміни, не навчені правила. Порожній список — нормально:
      звичайні слова керуються в «Навчанні», позивні — в аліасах позивних.</p>`}
    <details class="list-help"><summary>${title}: як писати рядки</summary><p class="muted small">${help}</p></details>
    <p class="muted small list-applied">Ревізія ${data.revision}. ${applied}</p>
  <//>`;
}
