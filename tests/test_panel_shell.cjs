// Панель (local_admin): структура розділів, старі адреси ?view= і пошук по панелі.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const js = name => pathToFileURL(path.join(__dirname, '../local_admin/js', name)).href;

// Модулям каркаса потрібні лише кілька браузерних глобалів під час імпорту.
globalThis.window ??= { addEventListener() {} };
globalThis.location ??= { search: '', pathname: '/' };
globalThis.history ??= { pushState() {}, replaceState() {} };
globalThis.matchMedia ??= () => ({ matches: false, addEventListener() {} });
globalThis.document ??= { addEventListener() {}, removeEventListener() {} };

test('кожна вкладка належить одному розділу, ідентифікатори не повторюються', async () => {
  const { SECTIONS, TABS, MOBILE_BAR, SECTION } = await import(js('routes.js'));
  const ids = SECTIONS.flatMap(s => s.tabs.map(t => t.id));
  assert.equal(new Set(ids).size, ids.length);
  assert.equal(Object.keys(TABS).length, ids.length);
  for (const id of MOBILE_BAR) assert.ok(SECTION[id], id);
});

test('меню за частотою: щоденні розділи вгорі, «Обслуговування» — суцільною групою знизу', async () => {
  const { SECTIONS, MOBILE_BAR, SECTION } = await import(js('routes.js'));
  const first = SECTIONS.findIndex(s => s.service);
  assert.ok(first > 0 && SECTIONS.slice(first).every(s => s.service), 'рідкі розділи — після щоденних');
  assert.deepEqual(SECTIONS.slice(0, 4).map(s => s.id), ['overview', 'archive', 'codes', 'recognition']);
  for (const id of MOBILE_BAR) assert.ok(!SECTION[id].service, `${id} у нижньому меню — щоденний`);
});

test('старі адреси ведуть у нові місця', async () => {
  const { viewFromName } = await import(js('routes.js'));
  assert.equal(viewFromName('codes'), 'codes');
  assert.equal(viewFromName('phrases'), 'recordings');
  assert.equal(viewFromName('services'), 'system');   // розділ → перша вкладка
  assert.equal(viewFromName('more'), 'more');
  assert.equal(viewFromName('немає такого'), 'overview');
});

test('пошук знаходить копії, Telegram і пороги, а запис — в архіві', async () => {
  const { find } = await import(js('search.js'));
  const first = query => find(query)[0];
  assert.equal(first('копі').view, 'backups');
  assert.ok(find('telegram').some(e => e.view === 'telegram' && !e.anchor));   // своя вкладка «Служби → Telegram»
  assert.ok(find('telegram').some(e => e.view === 'telegram' && e.anchor === 'telegram-retention'));
  assert.equal(first('пороги').view, 'settings');
  assert.deepEqual(first('1a2b3c4d').params, { q: '1a2b3c4d' });
  assert.deepEqual(first('№253').params, { q: '№253' });
  assert.equal(find('ПРИВ\'ЯЗАТИ')[0].anchor, 'tailscale-users');   // регістр і апостроф не заважають
  assert.deepEqual(find('   '), []);
  // Кожен параметр «Порогів» знаходиться за назвою чи ключем і веде до свого поля.
  assert.ok(find('min_rms').some(e => e.view === 'settings' && e.anchor === 'set-MIN_RMS'));
  assert.equal(first('тиша до завершення').anchor, 'set-SILENCE_END_MS');   // стара назва
  assert.equal(first('скільки тиші').anchor, 'set-SILENCE_END_MS');
});

test('«Потребує уваги»: непройдений майстер — лише на Pi, з числом кроків', async () => {
  const { healthItems } = await import(js('health.js'));
  const steps = [{ title: 'Модель', state: 'todo', summary: '' }, { title: 'Telegram', state: 'todo', summary: '' }, { title: 'Мережа', state: 'done' }];
  const ok = { ok: true };
  const item = healthItems(null, ok, { platform: 'linux', steps }).find(i => i.key === 'setup');
  assert.equal(item.value, 'не налаштовано 2 кроки');
  const optional = [{ title: 'Mini App', state: 'todo', summary: '', optional: true }];
  assert.equal(healthItems(null, ok, { platform: 'linux', steps: optional }).find(i => i.key === 'setup'), undefined);
  assert.equal(healthItems(null, ok, { platform: 'darwin', steps }).find(i => i.key === 'setup'), undefined);
  assert.equal(healthItems(null, ok, { platform: 'linux', steps: steps.slice(2) }).find(i => i.key === 'setup'), undefined);
});

test('майстер: починає з першого обов\'язкового кроку, позивний — рядок словника', async () => {
  const { firstStep, callsignLine } = await import(js('pages/setup.js'));
  const steps = (...todo) => ['tailscale', 'database', 'telegram', 'sound', 'model', 'miniapp'].map(id => ({ id, state: todo.includes(id) ? 'todo' : 'done', optional: id === 'miniapp' }));
  assert.equal(firstStep(steps('telegram', 'database', 'miniapp')), 'database');
  assert.equal(firstStep(steps('miniapp')), 'finish');
  assert.equal(callsignLine(' вишня ', ''), 'вишня');
  assert.equal(callsignLine('береза:', '31, 56 700-710'), 'береза: 31 56 700-710');
  assert.ok(!callsignLine('  ', '31'));
});

test('refresh після запису не задовольняється запитом, що вже летів', async () => {
  const { resource, refresh } = await import(js('store.js'));
  const r = resource('/api/test-refresh');
  const answers = [], started = [];
  r.load = () => {
    if (r.inflight) return r.inflight;
    started.push(1);
    r.inflight = new Promise(done => answers.push(done)).then(v => { r.data.value = v; r.inflight = null; return v; });
    return r.inflight;
  };
  r.load();                                   // фоновий опит до запису
  const first = refresh('/api/test-refresh'), second = refresh('/api/test-refresh');
  assert.equal(first, second);                // кілька записів поспіль — один повтор
  answers[0]('старе');
  await new Promise(f => setTimeout(f, 5));
  assert.equal(started.length, 2);
  answers[1]('нове');
  assert.equal(await first, 'нове');
  assert.equal(r.data.value, 'нове');
});
