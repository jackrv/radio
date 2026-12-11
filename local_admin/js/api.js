// Транспорт API: без DOM і без стану сторінок.
const pendingReads = new Map();

// Однакові одночасні GET-запити об'єднуються в один.
export function request(path, method = "GET", body, headers = {}) {
  if (method !== "GET") return send(path, method, body, headers);
  const key = JSON.stringify([path, Object.entries(headers).sort()]);
  let pending = pendingReads.get(key);
  if (!pending) {
    pending = send(path, method, body, headers);
    pendingReads.set(key, pending);
    const clear = () => { if (pendingReads.get(key) === pending) pendingReads.delete(key); };
    pending.then(clear, clear);
  }
  return pending;
}

async function send(path, method, body, headers) {
  const options = { method, headers, credentials: "same-origin", cache: "no-store" };
  if (body !== undefined) {
    if (body instanceof Blob) options.body = body;
    else { options.body = JSON.stringify(body); options.headers = { ...headers, "Content-Type": "application/json" }; }
  }
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await fetch(path, { ...options, signal: controller.signal });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      const failure = new Error(typeof error.detail === "string" ? error.detail
        : response.status >= 500 ? `Сервер зараз не відповів (HTTP ${response.status}). Спробуйте ще раз за хвилину.`
        : [401, 403].includes(response.status) ? `Вхід у панель не підтверджено (HTTP ${response.status}). Оновіть сторінку; якщо не допомогло — нове посилання: ./r345 link.`
        : `Запит не виконано (HTTP ${response.status}).`);
      failure.status = response.status;
      throw failure;
    }
    if (response.status === 204) return null;
    return await ((response.headers.get("content-type") || "").includes("json") ? response.json() : response.blob());
  } catch (error) {
    if (error.name === "AbortError") error = new Error("Сервер не відповів за 30 с. Перевірте стан перед повтором.");
    // Відсутність відповіді не доводить, що сервер не виконав запис.
    if (!["GET", "HEAD"].includes(method) && !error.status) {
      error.uncertain = true;
      error.message += " Результат операції невідомий; перевірте збережені дані або список завдань.";
    }
    throw error;
  } finally { clearTimeout(timeout); }
}
