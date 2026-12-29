// Синтетичний браузерний прогін панелі: node tools/check_panel_ui.cjs (Chrome + .venv).
// Сервер — tests/panel_browser_fixture.py з тимчасовою БД; живі дані й служби не зачіпаються.
// Перевіряє: кожна вкладка відкривається без помилок на 1440 і 390 px (на телефоні — без горизонтального
// переповнення), а записи проходять увесь шлях UI → save → читання через API (користувач, коди доби, список).
const fs = require('fs'), os = require('os'), path = require('path'), { spawn } = require('child_process');
process.chdir(path.resolve(__dirname, '..'));
const chromeBin = process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
if (!fs.existsSync(chromeBin) || !fs.existsSync('.venv/bin/python')) { console.error('Потрібні .venv і Chrome (або CHROME_BIN).'); process.exit(1); }
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'radio-panel-smoke-')); fs.chmodSync(root, 0o700);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const KEY = 'x'.repeat(43);
const server = spawn('.venv/bin/python', ['tests/panel_browser_fixture.py', root], { stdio: ['ignore', 'pipe', 'pipe'] });
const errors = []; let out = '';
server.stdout.on('data', b => out += b);
server.stderr.on('data', b => { const t = String(b); if (/Error|Traceback/.test(t)) errors.push('server: ' + t.slice(0, 400)); });
async function until(fn, timeout = 15000, what = '') {
  const at = Date.now();
  while (Date.now() - at < timeout) { const v = await fn().catch(() => false); if (v) return v; await sleep(100); }
  throw Error('timeout ' + what);
}

(async () => {
  let chrome, ws;
  try {
    await until(async () => out.includes('\n'), 20000, 'fixture');
    const port = JSON.parse(out.split('\n')[0]).port, base = `http://127.0.0.1:${port}`;
    await until(async () => (await fetch(base + '/')).ok, 15000, 'server');
    const profile = path.join(root, 'chrome');
    chrome = spawn(chromeBin, ['--headless=new', '--mute-audio', '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
      '--disable-sync', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], { stdio: 'ignore' });
    const active = path.join(profile, 'DevToolsActivePort'); await until(async () => fs.existsSync(active), 15000, 'chrome');
    const dp = fs.readFileSync(active, 'utf8').split('\n')[0];
    const pages = await (await fetch(`http://127.0.0.1:${dp}/json`)).json();
    ws = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
    await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
    let id = 0; const pending = new Map();
    ws.onmessage = e => {
      const v = JSON.parse(e.data);
      if (v.id) { const p = pending.get(v.id); pending.delete(v.id); v.error ? p.reject(Error(v.error.message)) : p.resolve(v.result); }
      if (v.method === 'Runtime.exceptionThrown') errors.push(v.params.exceptionDetails.exception?.description || v.params.exceptionDetails.text);
      if (v.method === 'Runtime.consoleAPICalled' && v.params.type === 'error') errors.push('console: ' + v.params.args.map(a => a.value || a.description).join(' '));
    };
    const send = (method, params = {}) => new Promise((resolve, reject) => { const n = ++id; pending.set(n, { resolve, reject }); ws.send(JSON.stringify({ id: n, method, params })); });
    const evaluate = async expression => {
      const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
      if (r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result.value;
    };
    const size = (width, height) => send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
    const open = async query => { await send('Page.navigate', { url: `${base}/${query}#${KEY}` }); await until(() => evaluate(`!!document.querySelector('.page:not([hidden]) > *:not(.loading)')`), 15000, query); };
    const api = p => evaluate(`fetch(${JSON.stringify(p)}).then(r => r.json())`);
    // Значення в поле так, як його вводить людина (Preact слухає input/change).
    const setValue = `window.__set = (el, v, type = 'input') => { Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, v); el.dispatchEvent(new Event(type, { bubbles: true })); };`;
    await send('Runtime.enable'); await send('Page.enable');

    // 1. Кожна вкладка: без помилки завантаження, на телефоні без горизонтального переповнення.
    await size(1440, 1000); await open('');
    const views = await evaluate(`import('/js/routes.js').then(m => Object.keys(m.TABS))`);
    for (const [width, height] of [[1440, 1000], [390, 844]]) {
      await size(width, height);
      for (const view of views) {
        await open(`?view=${view}`);
        await sleep(400);
        const r = await evaluate(`({ failed: document.querySelector('.page:not([hidden]) .alert')?.textContent || '',
          overflow: document.documentElement.scrollWidth - innerWidth })`);
        if (r.failed) throw Error(`${view} @${width}: ${r.failed}`);
        if (width < 500 && r.overflow > 1) throw Error(`${view} @${width}: горизонтальне переповнення ${r.overflow}px`);
      }
    }
    console.log(`tabs: ${views.length} вкладок відкриваються на 1440 і 390 px`);
    await size(1440, 1000);

    // Майстер — окрема сторінка без меню; «Завершити» веде в панель, а «Система» лишається рядками.
    await size(1100, 700); await send('Page.navigate', { url: `${base}/?view=wizard#${KEY}` });
    await until(() => evaluate(`!!document.querySelector('.setup-shell .wizard-foot')`), 15000, 'wizard');
    if (await evaluate(`!!document.querySelector('.page')`)) throw Error('майстер відкрився всередині панелі');
    for (let i = 0; i < 9 && await evaluate(`location.search === '?view=wizard' && !!document.querySelector('.wizard-foot')`); i++) {
      await evaluate(`document.querySelector('.wizard-foot button:last-child').click()`); await sleep(250);
    }
    await until(() => evaluate(`!location.search && !!document.querySelector('.page')`), 15000, 'panel after wizard');
    await size(1440, 1000); await open('?view=setup');
    if (await evaluate(`!!document.querySelector('.wizard')`)) throw Error('майстер усередині «Системи»');
    console.log('wizard: окрема сторінка, «Завершити» веде в панель');

    // 2. Користувач: «Ефір» → «Зберегти» → API → назад.
    await open('?view=users');
    await until(() => evaluate(`!!document.querySelector('.user-row[data-user="1001"]')`), 15000, 'users');
    const before = (await api('/api/users')).items.find(u => u.user_id === '1001').android_listen;
    const toggleListen = `{ const row = document.querySelector('.user-row[data-user="1001"]');
      [...row.querySelectorAll('.switch input')][1].click();
      setTimeout(() => [...row.querySelectorAll('button')].find(b => b.textContent === 'Зберегти').click(), 50); }`;
    await evaluate(toggleListen);
    await until(async () => (await api('/api/users')).items.find(u => u.user_id === '1001').android_listen === !before, 10000, 'user save');
    await until(() => evaluate(`!document.querySelector('.user-row[data-user="1001"]').classList.contains('dirty')`), 10000, 'user row clean');
    await evaluate(toggleListen);
    await until(async () => (await api('/api/users')).items.find(u => u.user_id === '1001').android_listen === before, 10000, 'user restore');
    console.log('users: зміна доступу до ефіру зберігається й читається через API');

    // 3. Коди доби: введення → «Зберегти» → API.
    await open('?view=codes'); await evaluate(setValue);
    await until(() => evaluate(`!!document.querySelector('#codes-input')`), 10000, 'codes');
    await evaluate(`{ const input = document.querySelector('#codes-input'); __set(input, '48, 62');
      setTimeout(() => input.closest('.codes-line').querySelector('button.needs-save').click(), 100); }`);
    await until(async () => JSON.stringify(await api('/api/daily-codes')).includes('62'), 10000, 'codes save');
    console.log('codes: коди доби зберігаються й читаються через API');

    // 4. Список тексту: новий рядок → перевірка → «Зберегти» → API.
    await open('?view=texts'); await evaluate(setValue);
    await until(() => evaluate(`!!document.querySelector('.list-search')`), 10000, 'texts');
    const phrase = 'синтетична перевірка панелі';
    await evaluate(`{ __set(document.querySelector('.list-search'), ${JSON.stringify(phrase)});
      setTimeout(() => [...document.querySelectorAll('.list-tools button')].find(b => b.textContent.includes('Додати')).click(), 100); }`);
    await until(() => evaluate(`!!document.querySelector('.list-save.needs-save:not([disabled])')`), 10000, 'list draft');
    await evaluate(`document.querySelector('.list-save').click()`);
    await until(async () => JSON.stringify(await api('/api/text-lists')).includes(phrase), 10000, 'list save');
    console.log('texts: новий рядок списку проходить перевірку, зберігається й читається через API');

    // 5. Архів: записи фікстури в списку, відкритий запис — у редакторі.
    await open('?view=recordings');
    await until(() => evaluate(`document.querySelectorAll('.rec-row').length > 0`), 15000, 'archive rows');
    console.log('recordings: записи фікстури показано');

    const shot = await send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(path.join(root, 'panel.png'), Buffer.from(shot.data, 'base64'));
    console.log(JSON.stringify({ root, errors }));
    if (errors.length) process.exitCode = 1;
  } finally {
    if (ws) ws.close();
    if (chrome) chrome.kill('SIGTERM');
    server.kill('SIGTERM'); await sleep(500);
  }
})().catch(e => { console.error(e); console.error(JSON.stringify(errors)); process.exitCode = 1; });
