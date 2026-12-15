"use strict";

// Shared transport for management screens. No credentials or phrase text in storage.
window.Radio345 = (() => {
  // Адреса API — свого пристрою (Tailscale Funnel, *.ts.net): її дає бот у посиланні ?api=…
  // Запам'ятовується для старих кнопок без неї; адреса не є секретом.
  const base = (() => {
    const valid = value => {
      try {
        const url = new URL(value);
        return url.protocol === "https:" && url.hostname.endsWith(".ts.net") && !url.port && url.pathname === "/"
          && !url.search && !url.username ? url.origin : null;
      } catch (_) { return null; }
    };
    const fixed = document.querySelector('meta[name="radio345-api"]')?.content;
    if (fixed) return fixed;   // перегляд у локальній панелі
    const given = valid(new URLSearchParams(location.search).get("api") || "");
    try {
      if (given) localStorage.setItem("radio345-api", given);
      return given || valid(localStorage.getItem("radio345-api") || "") || "";
    } catch (_) { return given || ""; }
  })();
  // Доступність сервера: будь-яка HTTP-відповідь — сервер на зв’язку;
  // збій fetch (вимкнений Mac, тунель без CORS) або тайм-аут — недоступний.
  const connectionListeners = [];
  function report(reachable) {
    for (const listener of connectionListeners) {
      try { listener(reachable); } catch (_) { /* екран стану не має ламати запит */ }
    }
  }
  function onConnection(listener) { connectionListeners.push(listener); }
  async function request(path, method = "GET", body, format = "json") {
    const initData = window.Telegram?.WebApp?.initData;
    if (!initData) throw new Error("Відкрий панель через Telegram-бота.");
    if (!base) { report(false); throw new Error("Адреса пристрою невідома: відкрий Mini App кнопкою бота."); }
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(base + path, {
        method,
        headers: {
          Authorization: `tma ${initData}`,
          ...(body === undefined ? {} : { "Content-Type": "application/json" })
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
        credentials: "same-origin", cache: "no-store", referrerPolicy: "no-referrer"
      });
      report(true);
      if (!response.ok) {
        const messages = {
          401: "Авторизація застаріла. Закрий і знову відкрий Mini App.",
          403: "Недостатньо прав для цієї дії.",
          404: "Запис більше недоступний.",
          409: "Дані змінилися. Онови список і повтори виправлення.",
          503: "База тимчасово недоступна. Повтори спробу пізніше."
        };
        let message = messages[response.status] || `Помилка API: HTTP ${response.status}`;
        if (response.status === 422) {
          const error = await response.json().catch(() => ({}));
          message = typeof error.detail === "string" ? error.detail : "Перевір значення полів.";
        }
        const error = new Error(message);
        error.status = response.status;
        throw error;
      }
      return format === "blob" ? await response.blob() : await response.json();
    } catch (error) {
      if (error.name === "AbortError") {
        report(false);
        const timeout = new Error("Сервер не відповів протягом 15 секунд. Повтори спробу.");
        timeout.unreachable = true;
        throw timeout;
      }
      if (error?.name === "TypeError") {
        report(false);
        error.unreachable = true;
      }
      throw error;
    } finally {
      window.clearTimeout(timer);
    }
  }
  let me;
  function user() {
    if (!me) me = request("/api/me").then(value => {
      document.body.dataset.role = value.role;
      return value;
    }).catch(error => { me = null; throw error; });
    return me;
  }
  return { request, user, onConnection };
})();
