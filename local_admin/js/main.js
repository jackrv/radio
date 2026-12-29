// Вхід і запуск нової панелі. Ключ приходить у посиланні (#ключ), сервер ставить cookie на 30 днів.
import { html, render, useState } from "./lib.js";
import { request } from "./api.js";
import { refresh } from "./store.js";
import { Shell } from "./shell.js";
import { installAudio } from "./audio.js";
import { prefetchPages } from "./page.js";
import Setup from "./pages/setup.js";

// Майстер першого ввімкнення — окрема сторінка без меню; у панелі ті самі кроки — рядки «Системи».
const WIZARD = new URLSearchParams(location.search).get("view") === "wizard";

// Де ця панель, видно з адреси: 127.0.0.1 — цей комп'ютер, інакше — пристрій через Tailscale. Текст у `…` — команда.
function accessHelp(host, origin) {
  const local = host === "127.0.0.1" || host === "localhost";
  const name = /^[\d.]+$/.test(host) ? "radio345" : host.split(".")[0];
  return local ? {
    steps: ["Тут, у теці проєкту: `.venv/bin/python -m server.api.local_dashboard --open` — відкриє панель із ключем у браузері за замовчуванням.",
      "Щоб увійти саме в цьому браузері — `./r345 link` там само: скопіює посилання, вставте його в адресний рядок."],
    where: `Панель на цьому комп'ютері: ${origin}; вхід діє 30 днів.`,
  } : {
    steps: ["Найпростіше: адміністратор пише своєму боту `/panel` — у відповідь прийде кнопка входу.",
      `Без бота: на ${name} у теці проєкту: \`./r345 link\` — покаже посилання \`http://${name}:8766/#ключ\``,
      "Вставте посилання в адресний рядок цього браузера (саме http://, не https)."],
    where: `Панель на ${name}: http://${name}:8766/; лише ваші пристрої в Tailscale, вхід діє 30 днів.`,
  };
}


const command = text => text.split("`").map((part, n) => (n % 2 ? html`<code>${part}</code>` : part));

function AccessScreen({ error, hadToken }) {
  const denied = error?.status === 401 || error?.status === 403;
  const reason = !denied
    ? `Панель не змогла отримати дані (${error?.message || "немає відповіді"}). Можливо, служби саме перезапускаються — спробуйте за хвилину.`
    : hadToken ? "Посилання з ключем не підійшло: ключ змінено (--rotate-key) або посилання застаріле. Візьміть нове — способи нижче."
    : "Цей браузер ще не входив у панель. Вхід зберігається в самому браузері, тож у новому браузері чи приватному вікні його немає.";
  const help = accessHelp(location.hostname, location.origin);
  const steps = [...help.steps, "У посиланні ключ: нікому його не пересилайте.",
    "Якщо після входу знову бачите цей екран — браузер не зберігає cookie для цієї адреси (приватне вікно чи блокування cookie)."];
  return html`<section class="access-screen"><div class="access-card">
    <h1>Потрібен вхід у панель</h1>
    <p class="access-reason">${reason}</p>
    <ol class="access-steps">${steps.map(text => html`<li>${command(text)}</li>`)}</ol>
    <p class="muted small">${help.where}</p>
    <button type="button" onClick=${() => location.reload()}>Спробувати ще раз</button>
  </div></section>`;
}

function App({ initialError, hadToken }) {
  const [error] = useState(initialError);
  return error ? html`<${AccessScreen} error=${error} hadToken=${hadToken} />` : WIZARD ? html`<main class="setup-shell"><${Setup} mode="wizard" /></main>` : html`<${Shell} />`;
}

async function start() {
  const token = location.hash.slice(1);
  // Ключ не лишається в адресі й історії браузера.
  if (token) history.replaceState(null, "", location.pathname + location.search);
  let error = null;
  try {
    if (token) await request("/session", "POST", { token });
    await refresh(WIZARD ? "/api/setup" : "/api/overview");
  } catch (failure) { error = failure; }
  if (!WIZARD) { installAudio(); prefetchPages(); }
  const root = document.getElementById("app");
  root.replaceChildren();
  render(html`<${App} initialError=${error} hadToken=${Boolean(token)} />`, root);
}

// Посилання з ключем, відкрите в тій самій вкладці, міняє лише #… — сторінка сама не перезавантажиться.
window.addEventListener("hashchange", () => { if (location.hash.length > 1) location.reload(); });
start();
