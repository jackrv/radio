// «Розпізнавання → Словники»: позивні, команди й Telegram (/watch). Один словник на екрані, чернетки кожного
// зберігаються до «Зберегти»; пропозиції з «Потребує уваги» вставляються видимою чернеткою (не зберігаються самі).
import { html, useEffect, useState } from "../lib.js";
import { request } from "../api.js";
import { refresh, useResource } from "../store.js";
import { handoff } from "../labels.js";
import { Pending, note } from "../ui.js";
import { ListEditor, ListPicker } from "../lists/editor.js";
import { buildRows, draftOptions, fromLines, insertDictionaryLines, rowsDirty, toLines } from "../lists/lines.js";

const PATH = "/api/dictionaries";
const KEY = "radio345:dictionary";
export const DICTIONARIES = {
  callsigns: ["Позивні", "«назва: номери»: «береза: 31 56 700-710». Без номерів — позивний, що звучить сам: «вишня». «*» — будь-який номер. Порожнім словник позивних лишити не можна."],
  commands: ["Команди", "«назва номер» так, як вимовляють: «злива 42 42» (номер 4242). Без номера — ключове слово: «грім». Кілька номерів — через двокрапку: «злива: 4242 2727»."],
  telegram: ["Telegram (/watch)", "Що надсилати підписникам /watch. «береза: 56» — лише з цим номером; «вишня» без номера — і сам позивний без номера (на шум Whisper іноді вигадує такі слова); «вишня: *» — з будь-яким номером."],
};

export default function Dictionaries({ params, active }) {
  const data = useResource(PATH, 60000).data.value;
  const [kind, setKind] = useState(() => {
    const k = params.list || (() => { try { return localStorage.getItem(KEY); } catch (_) { return null; } })();
    return DICTIONARIES[k] ? k : "callsigns";
  });
  const [drafts, setDrafts] = useState({});   // kind → { rows, version, undo?, reveal? }
  const [errors, setErrors] = useState({});
  useEffect(() => { if (DICTIONARIES[params.list]) setKind(params.list); }, [params.list]);
  const pick = k => { setKind(k); try { localStorage.setItem(KEY, k); } catch (_) { /* сесія */ } };

  // Пропозиція з «Огляду»: дописати номер позивного в чернетку й показати його.
  useEffect(() => {
    const h = handoff.value;
    if (!active || !data || h?.kind !== "dictionary-insert" || !DICTIONARIES[h.list]) return;
    handoff.value = null;
    const saved = data[h.list].entries, before = drafts[h.list]?.rows;
    const text = before ? toLines(before.map(r => ({ raw_line: r.raw, enabled: r.enabled }))) : toLines(saved);
    const result = insertDictionaryLines(text, h);
    const options = draftOptions(result.text, result.highlights, h);
    pick(h.list);
    if (!result.added) note("Запропонований рядок уже є у словнику — нічого не додано.");
    setDrafts(d => ({ ...d, [h.list]: { rows: buildRows(fromLines(result.text), saved, { spotlight: options.spotlight }), version: data[h.list].version,
      undo: result.added ? before || null : undefined, reveal: { selections: options.selections } } }));
  }, [handoff.value, active, data]);
  useEffect(() => {
    const leave = e => { if (data && Object.entries(drafts).some(([k, d]) => rowsDirty(d.rows, data[k].entries))) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [drafts, data]);

  if (!data) return html`<${Pending} path=${PATH} lines=${5} />`;
  const dictionary = data[kind], [title, help] = DICTIONARIES[kind];
  const draft = drafts[kind];
  const rows = draft?.rows || buildRows(dictionary.entries, dictionary.entries);
  const setRows = fn => setDrafts(d => {
    const current = d[kind]?.rows || buildRows(dictionary.entries, dictionary.entries);
    return { ...d, [kind]: { ...d[kind], rows: typeof fn === "function" ? fn(current) : fn, version: d[kind]?.version ?? dictionary.version } };
  });
  const undo = draft?.undo !== undefined ? { label: "Прибрати вставлене", run: () => setDrafts(d => {
    const next = { ...d };
    if (draft.undo) next[kind] = { rows: draft.undo, version: draft.version }; else delete next[kind];
    return next;
  }) } : null;
  async function save(entries) {
    setErrors(e => ({ ...e, [kind]: null }));
    try {
      await request(`${PATH}/${kind}`, "PUT", { entries, expected_version: draft?.version ?? dictionary.version });
      await refresh(PATH);
      setDrafts(d => { const next = { ...d }; delete next[kind]; return next; });
      note(`Словник «${title}» збережено. Приймач застосує зміни за кілька секунд.`);
    } catch (error) { setErrors(e => ({ ...e, [kind]: error.message })); }
  }
  const items = Object.entries(DICTIONARIES).map(([k, [t]]) => {
    const r = drafts[k]?.rows;
    return [k, t, (r ? r.filter(x => x.enabled && x.raw.trim()) : data[k].entries.filter(e => e.enabled)).length, Boolean(r && rowsDirty(r, data[k].entries))];
  });
  return html`<${ListEditor} key=${kind} lead=${html`<${ListPicker} items=${items} value=${kind} onPick=${pick} />`}
    rows=${rows} setRows=${setRows} baseline=${dictionary.entries} checkPath=${`${PATH}/${kind}/check`}
    onSave=${save} saveError=${errors[kind]} undo=${undo} reveal=${draft?.reveal}>
    <details class="list-help" open><summary>${title}: як писати рядки</summary><p class="muted small">${help}</p></details>
    <p class="muted small">Зміна словника впливає й на підказку Whisper; оцінка розпізнавання — аудіопрогоном у лабораторії.</p>
  <//>`;
}
