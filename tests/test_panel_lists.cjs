// Нова панель: рядки словників і текстових списків — вставка пропозицій, підсвічування, зіставлення чернетки.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const load = () => import(pathToFileURL(path.join(__dirname, '../local_admin/js/lists/lines.js')).href);

test('рядки: вимкнені через #, порожні пропускаються', async () => {
  const { toLines, fromLines } = await load();
  const entries = fromLines('альфа\n\n# бета\n  гама  ');
  assert.deepEqual(entries, [{ raw_line: 'альфа', enabled: true }, { raw_line: 'бета', enabled: false }, { raw_line: 'гама', enabled: true }]);
  assert.equal(toLines(entries), 'альфа\n# бета\nгама');
});

test('аліас позивного дописується до свого рядка й підсвічується лише він', async () => {
  const { insertListLines, draftOptions } = await load();
  const insert = { list: 'callsign_aliases', lines: [{ callsign: 'Альфа', line: 'альва' }, { callsign: 'Бета', line: 'бетта' }] };
  const r = insertListLines('альфа: алфа', insert);
  assert.equal(r.text, 'альфа: алфа, альва\nБета: бетта');
  assert.equal(r.added, 2);
  const o = draftOptions(r.text, r.highlights, insert);
  assert.deepEqual(o.spotlight, ['альфа: алфа, альва', 'Бета: бетта']);
  assert.deepEqual(o.selections.get('альфа: алфа, альва'), { start: 13, end: 18 });
  assert.equal(insertListLines(r.text, insert).added, 0);   // повтор не дублюється
});

test('номер позивного: дописати, увімкнути вимкнений, діапазон не дублювати', async () => {
  const { insertDictionaryLines } = await load();
  const text = 'альфа: 10 20-30\n# бета: 5';
  assert.equal(insertDictionaryLines(text, { lines: [{ callsign: 'альфа', number: '25' }] }).added, 0);
  const r = insertDictionaryLines(text, { lines: [{ callsign: 'альфа', number: '40' }, { callsign: 'бета', number: '5' }, { callsign: 'гама', number: '7' }] });
  assert.equal(r.text, 'альфа: 10 20-30 40\nбета: 5\nгама: 7');
  assert.equal(r.added, 3);
});

test('чернетка знає нові, змінені й тимчасово ввімкнені рядки', async () => {
  const { buildRows, rowChanged, rowsDirty, rowsToEntries } = await load();
  const saved = [{ raw_line: 'альфа: 1', enabled: true }, { raw_line: '{П}, прийом', enabled: false }];
  const rows = buildRows([{ raw_line: 'альфа: 1 2', enabled: true }, { raw_line: '{П}, прийом', enabled: false }, { raw_line: 'нове', enabled: true }],
    saved, { enable: ['{П}, прийом'] });
  assert.deepEqual(rows.map(r => [r.savedRaw, r.enabled, rowChanged(r)]),
    [['альфа: 1', true, true], ['{П}, прийом', true, true], [null, true, true]]);
  assert.equal(rowsDirty(buildRows(saved, saved), saved), false);
  assert.equal(rowsDirty(rows, saved), true);
  assert.deepEqual(rowsToEntries([{ raw: '  ', enabled: true }, { raw: ' x ', enabled: false }]), [{ raw_line: 'x', enabled: false }]);
});

test('вимкнення правила зі звіту впливу: аліас окремим вимкненим рядком', async () => {
  const { withoutImpactRule } = await load();
  const next = withoutImpactRule([{ raw_line: 'альфа: алфа, альва', enabled: true }], 'callsign_aliases', 'альва → альфа');
  assert.deepEqual(next, [{ raw_line: 'альфа: алфа', enabled: true }, { raw_line: 'альфа: альва', enabled: false }]);
  assert.throws(() => withoutImpactRule([], 'blacklist', 'немає'), /Правило вже змінено/);
});

test('кнопка «У словник» дописує номер у рядок позивного по порядку', async () => {
  const { withCallsign } = await load();
  const on = raw_line => ({ raw_line, enabled: true });
  const base = [on('альфа: 300 120'), { raw_line: 'бета: 5', enabled: false }, on('гама')];
  assert.deepEqual(withCallsign(base, 'Альфа: 168').map(e => e.raw_line), ['альфа: 120 168 300', 'бета: 5', 'гама']);
  assert.equal(withCallsign(base, 'альфа: 300'), base, 'повтор не змінює словник');
  assert.deepEqual(withCallsign(base, 'бета: 7').at(-1), on('бета: 7'), 'вимкнений рядок не чіпаємо');
  assert.equal(withCallsign(base, 'гама'), base);
  assert.deepEqual(withCallsign([on('дельта: *, 40-49')], 'дельта: 12').map(e => e.raw_line), ['дельта: * 12 40-49']);
});

test('пілюлі шаблонів: місця з рядка й вставка з пробілами', async () => {
  const { pillParts, insertSlot, ROLE_SLOTS } = await load();
  const parts = pillParts('{Від}, посилку не отримав, ...', ROLE_SLOTS);
  assert.deepEqual(parts.map(p => p.slot ? p.slot[1] : p.text), ['Від', ', посилку не отримав, ', '…']);
  assert.deepEqual(pillParts('{кому} {Хто}', ROLE_SLOTS).map(p => p.slot ? p.slot[1] : p.text), ['Кому', ' {Хто}']);
  assert.deepEqual(pillParts('прийом, я ;на,, ', 'words'), [{ word: 'прийом' }, { word: 'я' }, { word: 'на' }]);
  assert.deepEqual(insertSlot('посилку отримав', 0, 0, '{Від}'), { raw: '{Від} посилку отримав', caret: 6 });
  assert.deepEqual(insertSlot('{Від} посилку', 13, 13, '…'), { raw: '{Від} посилку …', caret: 15 });
});
