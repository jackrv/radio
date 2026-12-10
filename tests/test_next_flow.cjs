// Нова панель: модель схеми (local_admin/next/js/pages/flow-model.js) дає те саме, що й стара (15-flow.js).
// Коли стару панель приберуть, tests/test_flow_ui.cjs треба перевести на новий модуль.
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const source = require('./panel_source.cjs');

const old = vm.createContext({});
vm.runInContext(source.slice(source.indexOf('  function ago('), source.indexOf('  const now = ()')) +
  source.slice(source.indexOf('  function flowModel('), source.indexOf('  function flowRender(')) +
  '\nglobalThis.api={flowModel,flowLevel,flowChanges,flowPhoneCards};', old);

const devices = { marker: 'pi', mac: { model: { state: 'ready' }, processes: { worker: { alive: true } } },
  pi: { processes: { node: { alive: true }, asr: { alive: true }, api: { alive: true }, tunnel: { alive: false } } } };
const flows = [
  null,
  { seq: 1, home: null, age_s: 1, data: null },
  { seq: 2, home: 'pi', age_s: 1, data: { node: 'listening', air: true, transmitting: false, listeners: 1, queue: 2,
    whisper: { state: 'sending', age_s: 3, sent: 4 }, level: { rms: 0.02, peak: 0.3, phrase_rms: 0.004, phrase_age_s: 20, louder: [[0.015, 30]] },
    min_rms: 0.006, listeners_now: [{ user_name: 'Test user', name: 'Test phone', platform: 'iOS', duration_s: 60 }] } },
  { seq: 3, home: 'pi', age_s: 9, data: { node: 'paused', air: false, transmitting: true, whisper: { state: 'unavailable', age_s: 120 } } },
];

test('модель і рівень входу збігаються зі старою панеллю', async () => {
  const next = await import(pathToFileURL(path.join(__dirname, '../local_admin/next/js/pages/flow-model.js')).href);
  const until = { db: 2000, telegram: 500 };
  for (const flow of flows) {
    for (const state of [devices, null]) {
      assert.deepEqual(next.flowModel(flow, state, until, 1000), JSON.parse(JSON.stringify(old.api.flowModel(flow, state, until, 1000))));
    }
    assert.deepEqual(next.flowLevel(flow?.data), JSON.parse(JSON.stringify(old.api.flowLevel(flow?.data))));
    assert.deepEqual(next.flowPhoneCards(flow), JSON.parse(JSON.stringify(old.api.flowPhoneCards(flow))));
  }
  assert.deepEqual(next.flowChanges(flows[2].data, { ...flows[2].data, queue: 1, sent: 5 }), JSON.parse(JSON.stringify(
    old.api.flowChanges(flows[2].data, { ...flows[2].data, queue: 1, sent: 5 }))));
});
