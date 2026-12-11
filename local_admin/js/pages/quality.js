// «Якість → По днях»: якість розпізнавання за вашими еталонами. Один ряд підвкладок (по днях, що заважає, умови,
// позивні, числа, вплив правил, дообучення) і період розбору поруч; «показати →» відкриває ці записи в архіві.
import { html, useState } from "../lib.js";
import { request } from "../api.js";
import { useResource } from "../store.js";
import { navigate } from "../router.js";
import { handoff } from "../labels.js";
import { Pending, StatTile } from "../ui.js";
import { JobButton, JobStatus, useServerJob } from "../jobs.js";
import { fix, num } from "../format.js";

const TAB_KEY = "radio345:analysis-tab", DAYS_KEY = "radio345:errors-days";
const TABS = [["overview", "По днях"], ["errors", "Що заважає"], ["conditions", "Умови"], ["callsigns", "Позивні"],
  ["numbers", "Числа"], ["impact", "Вплив правил"], ["training", "Дообучення"]];
const ERROR_TABS = ["errors", "conditions", "callsigns", "numbers"];
const pct = v => (v == null ? "—" : `${Math.round(v * 100)} %`);
const dayKey = (shift = 0) => { const d = new Date(); d.setDate(d.getDate() + shift);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const saved = (key, fallback) => { try { return localStorage.getItem(key) ?? fallback; } catch (_) { return fallback; } };
const keep = (key, value) => { try { localStorage.setItem(key, value); } catch (_) { /* сесія */ } };
// Пошук архіву приймає до 200 знаків: перші 8 знаків ID (20 × 9 = 180) однозначні.
const showIds = ids => navigate("recordings", { params: { kind: "all", q: ids.slice(0, 20).map(id => id.slice(0, 8)).join(",") } });
const Open = ({ ids, title = "Відкрити ці записи в архіві", children = "показати →" }) =>
  html`<button type="button" class="link-button small q-open" disabled=${!ids?.length} title=${title} onClick=${() => showIds(ids)}>${children}</button>`;
const Bar = ({ share, tone = "" }) => html`<span class="q-track"><i class=${tone} style=${{ width: `${Math.max(2, Math.min(1, share || 0) * 100)}%` }}></i></span>`;

// ---------- По днях ----------
function Days({ errors }) {
  const r = useResource("/api/quality?days=60", 60000).data.value;
  if (!r) return html`<${Pending} path="/api/quality?days=60" lines=${5} />`;
  const sum = key => r.days.reduce((a, d) => a + (d[key] || 0), 0), share = (a, b) => (b ? a / b : null);
  const total = { day: "total", records: sum("records"), no_edits: sum("no_edits"), no_edits_share: share(sum("no_edits"), sum("records")),
    missed_share: share(sum("missed"), sum("records")), wer_raw: share(sum("raw_errors"), sum("words")), wer_final: share(sum("final_errors"), sum("words")),
    numbers: share(sum("numbers_ok"), sum("with_numbers")), recipient: share(sum("roles_ok"), sum("roles")) };
  const byDay = Object.fromEntries(r.days.map(d => [d.day, d])), today = byDay[dayKey()], yesterday = byDay[dayKey(-1)];
  const trend = (now, before) => {
    if (now == null || before == null) return "";
    const delta = (now - before) * 100;
    return `${delta >= 0 ? "▲" : "▼"} ${Math.abs(delta).toFixed(0)} п.п. до вчора${delta >= 0 ? "" : " ⚠"}`;
  };
  const f = errors?.effort;
  const cell = (v, good) => html`<td class="num">${v == null ? "—" : html`<span class="q-cell"><${Bar} share=${v} tone=${good ? "good" : "bad"} /><span>${pct(v)}</span></span>`}</td>`;
  return html`<div class="q-days">
    <div class="stat-row q-tiles">
      <${StatTile} main label="Без правок" value=${pct(today?.no_edits_share ?? total.no_edits_share)} bar=${today?.no_edits_share ?? total.no_edits_share}
        extra=${today ? `сьогодні · ${trend(today.no_edits_share, yesterday?.no_edits_share) || `за весь час ${pct(total.no_edits_share)}`}` : `за весь час · ${num(total.no_edits)} з ${num(total.records)}`}
        title="Фрази, де підсумковий текст збігся з еталоном слово в слово — головна мета" />
      ${f && errors.records > 0 && html`<${StatTile} label="≤ 1 правка" value=${pct((f.no_edits + f.one_word) / errors.records)}
        extra=${`ще ${num(f.one_word)} з одним словом · сер. ${fix(f.errors_mean, 1)} сл.`} title="Фрази без правок або з одним хибним словом. Клік — фрази з одним словом"
        onClick=${f.one_word_ids?.length ? () => showIds(f.one_word_ids) : null} />`}
      <${StatTile} label="Пропущено" value=${pct(today?.missed_share ?? total.missed_share)} extra=${today ? `сьогодні · за весь час ${pct(total.missed_share)}` : "за весь час"}
        title="Мовлення, з якого тексту не вийшло зовсім" />
      <${StatTile} label="WER до → після" value=${`${pct(total.wer_raw)} → ${pct(total.wer_final)}`} extra="Whisper → після обробки"
        title="Частка слів, записаних не так: сирий текст Whisper і після словників, шаблонів і правил" />
      <${StatTile} label="Номери точно" value=${pct(today?.numbers ?? total.numbers)} extra=${today ? `сьогодні ${trend(today.numbers, yesterday?.numbers)}` : "за весь час"} />
      <${StatTile} label="Адресат вірно" value=${pct(today?.recipient ?? total.recipient)} extra=${today ? `сьогодні · за весь час ${pct(total.recipient)}` : "за весь час"} />
      <${StatTile} label="Розмічено" value=${num(total.records)} extra=${today ? `сьогодні ${num(today.records)}` : "за 60 днів"} />
    </div>
    <div class="panel q-table">
      <table class="compact">
        <thead><tr><th>День</th><th class="num">Фраз</th><th>Без правок</th><th>Пропущено</th><th>WER Whisper</th><th>після обробки</th><th>Номери</th><th>Адресат</th></tr></thead>
        <tbody>${!r.days.length ? html`<tr><td colspan="8" class="muted">Розмічених записів мовлення за 60 днів немає. Розмітьте кілька в архіві.</td></tr>`
          : [total, ...[...r.days].reverse()].map(d => html`<tr key=${d.day} class=${d === total ? "total" : d.day === dayKey() ? "today" : ""}>
            <td class="nowrap">${d === total ? "Усього" : d.day === dayKey() ? "сьогодні" : `${d.day.slice(8, 10)}.${d.day.slice(5, 7)}`}</td>
            <td class="num">${num(d.records)}</td>${cell(d.no_edits_share, true)}${cell(d.missed_share, false)}${cell(d.wer_raw, false)}
            ${cell(d.wer_final, false)}${cell(d.numbers, true)}${cell(d.recipient, true)}</tr>`)}</tbody>
      </table>
    </div>
    <details class="q-help"><summary class="muted small">Що означають колонки</summary><p class="muted small">Кожен рядок — записи того дня, розмічені як «Мовлення».
      «Без правок» — частка фраз, де підсумковий текст збігся з еталоном слово в слово (головна мета). «Пропущено» — мовлення, з якого тексту не вийшло.
      WER — частка слів, записаних не так (менше — краще): Whisper — сирий текст, «після обробки» — після словників, шаблонів і навчених правил.
      «Номери» — фрази з числами, де всі числа збіглися; «Адресат» — програма правильно визначила, кому адресовано.</p></details>
  </div>`;
}

// ---------- Що заважає ----------
const KIND_HELP = { numbers: "числа почуто чи записано не так", regroup: "ті самі цифри, але інакше згруповані («4862» замість «48 62»)",
  callsigns: "позивний зі словника почуто як інше слово", words: "звичайні слова (не позивні й не числа)",
  inserted: "у тексті є слова, яких не казали", deleted: "сказане не потрапило в текст", missed: "з мовлення не вийшло жодного слова" };
const SUB_KIND = { callsign: "позивний", number: "число", word: "слово" };
function Errors({ e }) {
  const p = e.processing;
  const cats = Object.entries(e.categories).filter(([, c]) => c.count).sort((a, b) => b[1].count - a[1].count);
  return html`<div class="q-split">
    <section class="panel"><p class="q-head"><b>${num(e.with_edits)}</b> з ${num(e.records)} фраз потребували правок. Одна фраза може мати кілька причин.</p>
      ${cats.map(([key, c]) => html`<div key=${key} class="q-row"><span title=${KIND_HELP[key] || ""}>${c.title}</span>
        <${Bar} share=${c.count / Math.max(1, e.with_edits)} /><b>${num(c.count)}</b><${Open} ids=${c.ids} /></div>`)}
      <div class="q-proc"><span class="muted">Обробка після Whisper:</span>
        <button type="button" class="chip good" disabled=${!p.better} onClick=${() => showIds(p.better_ids)}>допомогла ${num(p.better)}</button>
        <button type="button" class=${`chip${p.worse ? " bad" : ""}`} disabled=${!p.worse} onClick=${() => showIds(p.worse_ids)}>зашкодила ${num(p.worse)}</button></div>
      ${[["Вигадані:", e.inserted], ["Пропущені:", e.deleted]].filter(([, list]) => list?.length).map(([title, list]) => html`<div class="q-words">
        <span class="muted small">${title}</span>${list.map(w => html`<span key=${w.word} class="chip">${w.word} ×${w.count}</span>`)}</div>`)}
    </section>
    <section class="panel"><h3 class="q-h3">Найчастіші заміни <span class="muted small">почуто → правильно</span></h3>
      ${e.substitutions.length ? e.substitutions.map(s => html`<button type="button" key=${`${s.from}>${s.to}`} class="q-sub" title="Показати ці записи в архіві" onClick=${() => showIds(s.ids)}>
          <span class="q-from">${s.from}</span><span class="muted">→</span><span class="q-to">${s.to}</span><span class=${`chip q-kind ${s.kind}`}>${SUB_KIND[s.kind] || s.kind}</span><b>×${s.count}</b></button>`)
        : html`<p class="muted small">Повторюваних замін (від 2 разів) немає.</p>`}
    </section>
  </div>`;
}

function Conditions({ c }) {
  if (!c) return html`<p class="muted">Даних про умови запису немає.</p>`;
  const group = (title, rows) => rows?.length > 0 && html`<section class="panel"><h3 class="q-h3">${title}</h3>
    ${rows.map(g => html`<div key=${g.title} class="q-row" title=${`${num(g.records)} фраз · у середньому ${fix(g.errors_mean, 1)} хибних слів${g.range ? ` · упевненість ${fix(g.range[0], 2)}…${fix(g.range[1], 2)}` : ""}`}>
      <span>${g.title}</span><${Bar} share=${g.share} /><b>${pct(g.share)}</b><${Open} ids=${g.ids} title="Фрази з правками в цій групі" /></div>`)}</section>`;
  const low = c.confidence?.[0], high = c.confidence?.[c.confidence.length - 1];
  return html`<div class="q-grid">
    ${group("Тривалість запису", c.duration)}${group("Гучність", c.loudness)}${group("Упевненість Whisper", c.confidence)}
    ${c.separation != null && html`<p class=${`q-verdict${c.separation >= 0.15 ? " good" : ""}`}>${c.separation >= 0.15
      ? `Упевненість Whisper добре передбачає правки: серед найменш упевнених без правок ${pct(low.share)}, серед найбільш — ${pct(high.share)}. За нею можна сортувати чергу розмітки.`
      : `Упевненість Whisper слабо передбачає правки (${pct(low.share)} проти ${pct(high.share)}) — сортувати за нею чергу немає сенсу.`}</p>`}
    <p class="muted small q-note">«Без правок» у кожній групі. Розбір — за обраним періодом.</p>
  </div>`;
}

function Callsigns({ e }) {
  const list = e.callsigns || [], cap = s => s.charAt(0).toUpperCase() + s.slice(1);
  if (!list.length) return html`<p class="muted">Позивних зі словника в еталонах за цей період немає.</p>`;
  return html`<section class="panel q-calls">
    <div class="q-call head muted small"><span>Позивний</span><span></span><span>вірно</span><span>почуто замість</span><span></span><span></span></div>
    ${list.map(c => html`<div key=${c.name} class="q-call"><b>${cap(c.name)}</b><${Bar} share=${c.share} tone="good" /><span class="num">${num(c.correct)} з ${num(c.total)}</span>
      <span class="q-heard">${c.heard.slice(0, 2).map(h => { const words = h.text.split(" ");
        const short = words.length > 3 || h.text.length > 24 ? `${words.slice(0, 3).join(" ").slice(0, 24)}…` : h.text;
        return html`<span class="chip" title=${h.text}>${short} ×${h.count}</span>`; })}
        ${c.missing > 0 && html`<span class="chip muted">пропущено ×${c.missing}</span>`}</span>
      <span class=${c.invented > c.correct ? "bad-text small" : "muted small"} title="Скільки разів Whisper вставив цей позивний там, де його не казали (найчастіше — з підказки)">
        ${c.invented ? `вигадано ×${c.invented}` : ""}</span>
      <${Open} ids=${c.ids} title="Фрази, де цей позивний почуто не так">→<//></div>`)}
    ${e.invented_only?.length > 0 && html`<p class="muted small">Вигадані, хоча в еталонах їх немає: ${e.invented_only.map(i => `${cap(i.name)} ×${i.count}`).join(", ")}.</p>`}
  </section>`;
}

function Numbers({ e }) {
  const list = e.number_confusions || [];
  if (!list.length) return html`<p class="muted">Повторюваних плутанин конкретних чисел немає.</p>`;
  return html`<section class="panel q-nums"><h3 class="q-h3">Плутанина чисел <span class="muted small">почуто → еталон, повторювані пари</span></h3>
    ${list.map(p => html`<div key=${`${p.from}>${p.to}`} class="q-num"><b class="q-from">${p.from}</b><span class="muted">→</span><b class="q-to">${p.to}</b>
      <b>×${p.count}</b><${Open} ids=${p.ids} title="Відкрити записи з цими числами" /></div>`)}</section>`;
}

// ---------- Вплив правил: які текстові правила лишити, які прибрати ----------
const IMPACT_NAMES = { phrase_template: "Шаблон звороту", phrase_pattern: "Шаблон фрази", text_alias: "Аліас тексту", callsign_alias: "Аліас позивного",
  short_garbage: "Фільтр короткого шуму", blacklist: "Чорний список", text_fix: "Виправлення тексту" };
const IMPACT_LISTS = { phrase_template: "phrase_templates", phrase_pattern: "phrase_patterns", text_alias: "aliases", callsign_alias: "callsign_aliases",
  short_garbage: "short_garbage", blacklist: "blacklist" };
const IMPACT_LABELS = { noise: "шум", room: "кімната" };
const GROUPS = [
  { effect: "harmful", title: "Шкодять — вимкнути", tone: "bad", about: "Без цього правила розмічені фрази були б точнішими. Вимкніть і перевірте ще раз." },
  { effect: "mixed", title: "І допомагають, і шкодять", tone: "warn", about: "Частину фраз правило виправляє, частину псує. Відкрийте приклади: якщо псує важливе — вимкніть." },
  { effect: "helpful", title: "Допомагають — лишити", tone: "ok", about: "" },
  { effect: "neutral", title: "Не спрацювали на розміченому", tone: "", about: "Нічого не змінили. Не шкодять; прибирати — лише якщо список захаращений." },
];
const plural = (n, one, few, many) => { const a = Math.abs(n) % 100, b = a % 10; return a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many; };
const phrases = n => `${num(n)} ${plural(n, "фразу", "фрази", "фраз")}`;
function impactSummary(i) {
  const parts = [];
  if (i.better) parts.push(`виправляє ${phrases(i.better)}`);
  if (i.worse) parts.push(`псує ${phrases(i.worse)}`);
  if (i.missed_delta > 0) parts.push(`губить мовлення: ${phrases(i.missed_delta)}`);
  if (i.missed_delta < 0) parts.push(`рятує від пропуску ${phrases(-i.missed_delta)}`);
  if (i.false_text_delta < 0) parts.push(`прибирає хибний текст на шумі: ${num(-i.false_text_delta)}`);
  if (i.false_text_delta > 0) parts.push(`додає хибний текст на шумі: ${num(i.false_text_delta)}`);
  if (i.no_edits_delta) parts.push(`«без правок» ${i.no_edits_delta > 0 ? "+" : ""}${num(i.no_edits_delta)}`);
  return parts.join(" · ") || "нічого не змінило";
}
// Вимкнення — лише чернетка в редакторі списку; зберігає власник після перевірки.
function disable(item) {
  if (item.kind === "text_fix") return navigate("settings", { params: { q: item.label.split("→")[0].trim() } });
  const list = IMPACT_LISTS[item.kind];
  if (!list) return;
  handoff.value = { kind: "rule-disable", type: list, label: item.label };
  navigate("texts", { params: { list } });
}
function ImpactRow({ item, compact }) {
  const examples = [...(item.examples || []), ...(item.false_text_examples || [])];
  return html`<div class="q-impact">
    <div class="q-impact-head"><span class="chip">${IMPACT_NAMES[item.kind] || item.kind}</span><b>${item.label}</b>
      ${!compact && html`<button type="button" class="ghost small-button" title="Відкрити, де правило вимикається; збереження — окремо" onClick=${() => disable(item)}>
        ${item.kind === "text_fix" ? "Вимкнути в налаштуваннях →" : "Вимкнути в списку →"}</button>`}</div>
    <div class="small">${impactSummary(item)}</div>
    ${!compact && examples.length > 0 && html`<details class="q-examples"><summary class="small">Що саме псує (${examples.length})</summary>
      ${examples.map(ex => html`<div key=${ex.id} class="q-example"><${Open} ids=${[ex.id]}>запис ${ex.id.slice(0, 8)}<//>
        ${ex.label ? html`<div class="small">${IMPACT_LABELS[ex.label] || ex.label} — з правилом: «${ex.current || "порожньо"}», без нього: «${ex.without || "порожньо"}»</div>`
          : html`<div class="small">з правилом: ${ex.current || "порожньо"}</div><div class="small">без нього: ${ex.without || "порожньо"}</div>
            <div class="small muted">сказано: ${ex.reference}</div>`}</div>`)}</details>`}
  </div>`;
}
function Impact() {
  const task = useServerJob({ kind: "impact", start: () => request("/api/quality/text-impact", "POST") });
  const r = task.job?.status === "done" ? task.job.result : null;
  const by = effect => (r?.checks || []).filter(i => i.effect === effect);
  return html`<section class="panel q-impacts">
    <div class="q-impact-bar"><${JobButton} task=${task} class="ghost small-button">Перевірити зараз<//>
      <span class="muted small">Програма по черзі вимикає кожне правило й дивиться на розміченому архіві, чи стало краще. Головне — перші два блоки.</span></div>
    <${JobStatus} task=${task} snapshotNote done=${r && (!r.records && !r.non_speech_records ? html`<p class="muted">Розмічених текстів для перевірки немає.</p>` : html`
      <div class="q-impact-sum">${GROUPS.map(g => html`<span key=${g.effect} class=${`chip ${g.tone}`}>${g.title.split(" — ")[0]}: ${num(by(g.effect).length)}</span>`)}
        <span class="muted small">на ${num(r.records)} фразах мовлення і ${num(r.non_speech_records)} записах шуму й кімнати</span></div>
      ${!r.checks.length && html`<p class="muted">Активних текстових правил для перевірки немає.</p>`}
      ${GROUPS.map(g => { const items = by(g.effect); return items.length > 0 && html`<section key=${g.effect} class=${`q-group ${g.tone}`}>
        <h3 class="q-h3">${g.title} (${num(items.length)})</h3>${g.about && html`<p class="muted small">${g.about}</p>`}
        ${g.effect === "neutral" ? html`<p class="small">${items.map(i => i.label).join(" · ")}</p>`
          : html`${items.slice(0, 30).map(i => html`<${ImpactRow} key=${`${i.kind}:${i.label}`} item=${i} compact=${g.effect === "helpful"} />`)}
            ${items.length > 30 && html`<p class="muted small">Показано 30 з ${num(items.length)}.</p>`}`}</section>`; })}
      <p class="muted small">${r.scope}</p>`)} />
  </section>`;
}

// ---------- Дообучення: скільки годин розмітки зібрано й вивантаження набору ----------
function Training() {
  const t = useResource("/api/training", 300000).data.value;
  const task = useServerJob({ kind: "training_export", start: () => request("/api/training/export", "POST") });
  const r = task.job?.status === "done" ? task.job.result : null;
  const hours = s => `${Math.floor(s / 3600)} год ${Math.round((s % 3600) / 60)} хв`;
  return html`<section class="panel q-training">
    <div class="q-impact-bar"><${JobButton} task=${task} class="ghost small-button">Вивантажити набір<//>
      <a class="button ghost small-button" href="/api/recordings/export" download title="Усі тексти, еталони й метрики архіву одним файлом">JSON архіву</a></div>
    <${JobStatus} task=${task} done=${r && html`<p class="small">Вивантажено ${r.records} записів (${Math.round(r.seconds / 60)} хв; навчання ${r.train}, перевірка ${r.test}) у ${r.path}</p>`} />
    ${!t ? html`<${Pending} path="/api/training" />` : html`${t.targets.map(target => html`<div key=${target.seconds} class="q-row">
        <span>${target.seconds / 3600} год</span><${Bar} share=${target.share} tone="good" /><b>${Math.round(target.share * 100)} %</b><span class="muted small">${hours(t.seconds)}</span></div>`)}
      <p class="muted small">Придатних записів: ${t.records}${t.too_long ? ` · довших за 30 с (не входять): ${t.too_long}` : ""}</p>`}
    <p class="muted small">Дообучення на вашому ефірі — найбільший запас точності. Потрібні розмічені записи «Мовлення» до 30 с; помітний ефект — від ~2 годин,
      добрий — ~5 годин. Вивантаження — локальна папка .local-training/ (WAV + metadata.jsonl, останні дні — окремо для перевірки), нікуди не надсилається.</p>
  </section>`;
}

export default function Quality({ params }) {
  const [tab, setTab] = useState(() => (TABS.some(([id]) => id === (params.tab || saved(TAB_KEY, ""))) ? params.tab || saved(TAB_KEY, "") : "overview"));
  const [days, setDays] = useState(() => saved(DAYS_KEY, "0"));
  const needErrors = tab === "overview" || ERROR_TABS.includes(tab);
  const errors = useResource(needErrors ? `/api/quality/errors?days=${days}` : null, 300000).data.value;
  const pick = id => { setTab(id); keep(TAB_KEY, id); };
  const body = tab === "overview" ? html`<${Days} errors=${errors} />` : tab === "impact" ? html`<${Impact} />` : tab === "training" ? html`<${Training} />`
    : !errors ? html`<${Pending} path=${`/api/quality/errors?days=${days}`} lines=${5} />` : !errors.records ? html`<p class="muted">Розміченого мовлення за цей період немає.</p>`
    : tab === "errors" ? html`<${Errors} e=${errors} />` : tab === "conditions" ? html`<${Conditions} c=${errors.conditions} />`
    : tab === "callsigns" ? html`<${Callsigns} e=${errors} />` : html`<${Numbers} e=${errors} />`;
  return html`<div class="quality-page">
    <div class="q-bar">
      <div class="list-picker" role="tablist">${TABS.map(([id, title]) => html`<button type="button" key=${id} role="tab" aria-selected=${tab === id}
        class=${`nav-chip${tab === id ? " on" : ""}`} onClick=${() => pick(id)}>${title}</button>`)}</div>
      ${ERROR_TABS.includes(tab) && html`<select aria-label="Період розбору" value=${days} onChange=${e => { setDays(e.currentTarget.value); keep(DAYS_KEY, e.currentTarget.value); }}>
        <option value="0">увесь архів</option><option value="7">7 днів</option><option value="1">24 год</option></select>`}
    </div>
    ${body}
  </div>`;
}
