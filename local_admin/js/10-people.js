  // ---------- Активність користувача ----------
  const ACTIONS = {
    archive_review: "Розмітка аудіоархіву", open: "Відкрито Mini App", correction: "Правка тексту", learning: "Рішення щодо навчання",
    mode: "Режим сповіщень", receiver: "Керування приймачем", dictionary: "Словник",
    rule: "Правило слів", rule_approval: "Дозвіл правила", user: "Зміна користувача",
    settings: "Налаштування розпізнавання", sample: "Зразок сигналу",
    delete: "Видалено повідомлення в себе", hide: "Приховано фразу для всіх",
    recall: "Видалено в Telegram у всіх (панель)", panel: "Дія в локальній панелі",
  };
  const DECISIONS_UA = { confirmed: "навчати", rejected: "не навчати", pending: "без рішення" };
  const when = ts => ts ? new Date(ts * 1000).toLocaleString("uk-UA") : "—";
  function activityTarget(item) {
    if (item.action==='archive_review') {
      const link=el('a','',`Запис ${item.target.slice(0,8)}`);
      link.href=`?view=recordings&q=${encodeURIComponent(item.target)}`;return link;
    }
    const event = /^db:(\d+)$/.exec(item.target || "");
    if (event) {
      const link = el("a", "", `№${event[1]}`);
      link.href = `?view=recordings&q=${encodeURIComponent("№" + event[1])}`;
      link.title = "Знайти запис в «Аудіоархіві»";
      return link;
    }
    if (item.action === "mode") return document.createTextNode(MODES[item.target] || item.target);
    return document.createTextNode(item.target || "");
  }
  function activityDetails(item) {
    const d = item.details || {};
    switch (item.action) {
      case 'archive_review': return `Розмітка: ${d.label}; символів: ${d.characters}${d.event_sync ? `; подія: ${d.event_sync}` : ''}`;
      case 'panel': return Object.entries(d).map(([key,value])=>`${key}: ${typeof value==='object' ? JSON.stringify(value) : value}`).join(' · ');
      case "correction": return d.changed ? `«${d.from}» → «${d.to}»` : "текст не змінено";
      case "learning": return `«${d.original}» → «${d.corrected}»: ${DECISIONS_UA[d.decision] || d.decision}`;
      case "mode": return d.via === "bot" ? "командою в боті" : "у Mini App";
      case "receiver": return d.minutes ? `пауза на ${d.minutes} хв` : "приймання відновлено";
      case "dictionary": return `діючих рядків: ${d.lines}`;
      case "rule": return d.disabled ? "вимкнено" : "увімкнено";
      case "rule_approval": return d.approved ? "дозволено" : "дозвіл знято";
      case "user": return [d.role && ROLES[d.role], d.enabled === false ? "вимкнено" : "", d.notify_mode && MODES[d.notify_mode]].filter(Boolean).join(" · ");
      default: return "";
    }
  }
  // Вибраний користувач запам’ятовується в цьому браузері.
  const ACTIVITY_KEY = "radio345.activityUser";
  let activityFilter = "all", activityRevision = 0, selectedActivityUser = "";
  const remembered = () => { try { return localStorage.getItem(ACTIVITY_KEY) || ""; } catch (_) { return ""; } };
  async function activity(userId) {
    const revision = ++activityRevision;
    userId = userId || selectedActivityUser || remembered();
    let result;
    try { result = await request(`/api/activity${userId ? `?user_id=${encodeURIComponent(userId)}` : ""}`); }
    catch (error) {
      if (revision !== activityRevision) return;
      if (!userId || error.status !== 404) throw error;
      try { localStorage.removeItem(ACTIVITY_KEY); } catch (_) {}
      result = await request("/api/activity");   // користувача вже немає — перший у списку
    }
    if (revision !== activityRevision) return;
    const select = $("activity-user");
    const s = result.selected;
    const signature = JSON.stringify(result.users);
    if (select.dataset.users !== signature) {
      select.replaceChildren(); select.dataset.users = signature;
      for (const u of result.users) {
        const button = el("button", "ghost", `${u.name || u.user_id} · ${ROLES[u.role] || u.role}${u.enabled ? "" : " · вимкнений"}`);
        button.type = "button"; button.dataset.userId = String(u.user_id);
        button.addEventListener("click", () => {
          activityFilter = "all";
          activity(String(u.user_id)).catch(error => note(error.message));
        });
        select.append(button);
      }
    }
    const cards = $("activity-cards"), table = $("activity-items");
    const wrap = table.parentElement, scroll = wrap?.scrollTop;
    cards.replaceChildren(); table.replaceChildren();
    if (!s) { selectedActivityUser = ""; cards.append(el("p", "muted", "Користувачів ще немає.")); return; }
    selectedActivityUser = String(s.user_id);
    try { localStorage.setItem(ACTIVITY_KEY, selectedActivityUser); } catch (_) {}
    for (const button of select.children) {
      const chosen = button.dataset.userId === selectedActivityUser;
      button.classList.toggle("on", chosen); button.setAttribute("aria-pressed", String(chosen));
    }
    const a = s.actions || {}, w = s.actions_week || {};
    const other = Object.entries(a).filter(([k]) => !["open", "correction", "learning", "mode"].includes(k)).reduce((n, [, v]) => n + v, 0);
    const MAIN = ["open", "correction", "learning"];
    const filters = { all: () => true, correction: i => i.action === "correction", learning: i => i.action === "learning",
                      open: i => i.action === "open", other: i => !MAIN.includes(i.action) };
    const FILTER_NAMES = { correction: "правки тексту", learning: "рішення щодо навчання", open: "відкриття Mini App", other: "інші дії" };
    const filterBy = key => { activityFilter = key; renderItems(); };
    const openEdits = () => {
      // Архів: усі записи з правками цього користувача.
      // Правки людини — пункт у списку «Що показати» (група «Правки людей у Mini App»).
      const name = result.users.find(u => String(u.user_id) === String(s.user_id))?.name || String(s.user_id);
      personOption(s.user_id, name, 0); $("recording-people").hidden = false;
      $("recording-view").value = `person:${s.user_id}`; $("recording-period").value = "";
      if (loaded.has("recordings")) { show("recordings"); action(() => recordings(true)); } else show("recordings");
    };
    const filterCard = (c, key, title) => { c.dataset.filter = key; return linked(c, () => filterBy(key), title); };
    cards.append(
      linked(card("Роль", ROLES[s.role] || s.role, `${s.enabled ? "активний" : "вимкнений"} · доступ з ${s.created_at || "—"}`, s.enabled ? "ok" : "bad"), () => show("users"), "Змінити роль і доступ"),
      linked(card("Сповіщення", MODES[s.notify_mode] || s.notify_mode || "—", "поточний режим"), () => show("users"), "Змінити режим сповіщень"),
      filterCard(card("Доставлено сповіщень", String(s.delivered.total), Object.entries(s.delivered.by_kind || {}).map(([k, v]) => `${k}: ${v}`).join(" · ") || "за весь час"), "all", "Показати всі дії"),
      linked(card("Правки тексту", String(a.correction || 0), `зі змінами: ${s.corrections_changed} · за 7 днів: ${w.correction || 0}`), openEdits, "Записи архіву з правками цього користувача"),
      filterCard(card("Рішення щодо навчання", String(a.learning || 0), `за 7 днів: ${w.learning || 0}`), "learning", "Показати лише рішення щодо навчання"),
      filterCard(card("Відкриття Mini App", String(a.open || 0), `останнє: ${when(s.last_activity)}`), "open", "Показати лише відкриття Mini App"),
      filterCard(card("Активних днів", String(s.active_days || 0), s.first_logged ? `журнал з ${when(s.first_logged)}` : "дій ще не записано"), "all", "Показати всі дії"),
      filterCard(card("Інші дії", String(other + (a.mode || 0)), `режим: ${a.mode || 0} · словники, правила, налаштування: ${other}`), "other", "Показати лише інші дії"),
    );
    function renderItems() {
      for (const c of cards.children) c.classList?.toggle("picked", !!c.dataset?.filter && c.dataset.filter === activityFilter && activityFilter !== "all");
      table.replaceChildren();
      const items = s.items.filter(filters[activityFilter] || filters.all);
      const head = el("tr");
      for (const h of ["Час", "Дія", "Об’єкт", "Подробиці"]) head.append(el("th", "", h));
      table.append(head);
      if (activityFilter !== "all") {
        const row = el("tr"), cell = el("td", "small muted");
        cell.colSpan = 4;
        const reset = el("button", "ghost", "показати всі"); reset.type = "button";
        reset.addEventListener("click", () => filterBy("all"));
        cell.append(`Показано: ${FILTER_NAMES[activityFilter]} (${items.length}) · `, reset);
        row.append(cell); table.append(row);
      }
      if (!items.length) {
        const row = el("tr"), cell = el("td", "muted", s.items.length ? "Таких дій серед останніх немає." : "Дій ще не записано. Вони з’являться, щойно користувач відкриє Mini App чи щось змінить.");
        cell.colSpan = 4; row.append(cell); table.append(row);
      }
      for (const item of items) {
        const row = el("tr"), target = el("td");
        target.append(activityTarget(item));
        row.append(el("td", "nowrap", when(item.ts)), el("td", "", ACTIONS[item.action] || item.action), target, el("td", "", activityDetails(item)));
        table.append(row);
      }
    }
    renderItems();
    if (wrap && scroll != null) wrap.scrollTop = scroll;
  }


  async function connectedListeners() {
    const box = $("users-connected");
    try {
      const data = await request("/api/listeners"), users = new Set(data.items.map(p => p.user_id).filter(Boolean));
      const title = el("h3", "", "Зараз слухають");
      const summary = el("p", "muted small", !data.available ? "Немає свіжих даних про аудіоз’єднання."
        : !data.items.length ? "Активних аудіоз’єднань немає." : `Користувачів: ${users.size} · пристроїв: ${data.items.length}`);
      const list = el("div", "flow-phones");
      for (const p of data.items) {
        const card = el("div", "flow-phone-card");
        const since = new Date(p.started_at * 1000).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" });
        card.append(el("span", "service-dot on", ""), el("strong", "", `${p.user_name} · ${p.name}`),
          el("span", "muted small", `з ${since} · ${ago(p.duration_s)} · ${p.channels.includes("live") ? "наживо" : "відібрані фрази"}`));
        list.append(card);
      }
      box.replaceChildren(title, summary, list);
      const names = new Map((data.devices || []).map(p => [p.id, p.name]));
      for (const label of document.querySelectorAll("[data-radio-device]")) label.textContent = names.get(label.dataset.radioDevice) || "Android · назва поки недоступна";
      for (const who of document.querySelectorAll("[data-user-devices]")) {
        const devices = new Map((data.devices || []).filter(p => p.user_id === who.dataset.userDevices).map(p => [p.id, p]));
        for (const id of JSON.parse(who.dataset.deviceIds || "[]")) if (!devices.has(id)) devices.set(id, { name: "Android", platform: "назва поки недоступна" });
        who.replaceChildren(...[...devices.values()].map(p => el("div", "muted small", `${p.name} · ${p.platform}`)));
      }
    } catch (_) {
      box.replaceChildren(el("p", "muted small", "Не вдалося оновити список слухачів."));
    }
  }

  async function users() {
    const archived = $("users-archived").checked;
    const result = await request(archived ? "/api/users?archived=true" : "/api/users");
    if (archived !== $("users-archived").checked) return;
    const table = $("users"), head = el("tr");
    table.replaceChildren();
    const headers = archived ? ["Користувач", "Tailscale", ""] : ["Доступ", "Користувач", "Назва", "Додатково", "Роль", "Telegram", "Ефір і передача", ""];
    headers.forEach((text, index) => {
      const access = !archived && index === 0;
      const cell = el("th", access ? "user-access" : "", text);
      if (access) cell.setAttribute("aria-label", "Доступ");
      head.append(cell);
    });
    table.append(head);
    if (archived && !result.items.length) {
      const row = el("tr"), cell = el("td", "muted", "Архів користувачів порожній");
      cell.colSpan = headers.length; row.append(cell); table.append(row);
    }
    for (const u of result.items) {
      const row = el("tr"), who = el("td", "user-identity");
      row.classList.toggle("user-card", !archived);
      who.append(el("div", "", u.telegram_name || (u.username ? "@" + u.username : "—")),
        el("div", "muted small", `${u.username && u.telegram_name ? "@" + u.username + " · " : ""}${u.user_id}`));
      const liveDevices = el("div"); liveDevices.dataset.userDevices = u.user_id;
      liveDevices.dataset.deviceIds = JSON.stringify((u.devices || []).map(d => d.id)); who.append(liveDevices);
      const identities = el("td", "small"); identities.dataset.tailscaleFor = u.user_id;
      const archive = el("button", "ghost", archived ? "Відновити" : "Прибрати");
      archive.dataset.userArchive = u.user_id;
      archive.addEventListener("click", () => {
        if (!archived && !twice(archive, "Прибрати й відкликати доступ? Ще раз")) return;
        action(async () => {
          await request(`/api/users/${u.user_id}/archive`, "PUT", { archived: !archived, expected_version: u.version });
          await users();
          note(archived ? "Користувача відновлено. Доступ можна ввімкнути у списку." : "Користувача переміщено до архіву. Доступ відкликано.");
        });
      });
      if (archived) {
        const controls = el("td"); controls.append(archive);
        row.append(who, identities, controls); table.append(row);
        continue;
      }
      const name = el("input"); name.maxLength = 80; name.value = u.display_name || ""; name.placeholder = "ім’я з Telegram";
      const role = el("select");
      for (const [k, v] of Object.entries(ROLES)) { const o = el("option", "", v); o.value = k; role.append(o); }
      role.value = u.role;
      const mode = el("select");
      for (const [k, v] of Object.entries(MODES)) { const o = el("option", "", v); o.value = k; mode.append(o); }
      mode.value = u.notify_mode;
      const restrict = () => {
        for (const o of mode.options) o.disabled = o.value === "all" && role.value !== "admin";
        if (mode.value === "all" && role.value !== "admin") mode.value = "commands";
      };
      role.addEventListener("change", restrict); restrict();
      const enabled = el("input"); enabled.type = "checkbox"; enabled.checked = u.enabled;
      enabled.setAttribute("role", "switch");
      enabled.setAttribute("aria-label", `Доступ до Radio 345 для ${u.name}`);
      const access = el("label", "user-access-toggle");
      access.title = "Доступ до Radio 345";
      const track = el("span", "user-access-track"); track.setAttribute("aria-hidden", "true");
      access.append(enabled, track);
      const android = el("input"); android.type = "checkbox"; android.checked = u.android_listen;
      android.dataset.androidListen = u.user_id;
      const air = el("label", "inline");
      air.title = "Дозвіл слухати на прив’язаних пристроях; власні пристрої адміністратора Tailscale мають окремий довірений доступ";
      air.append(android, document.createTextNode(" Слухати наживо"));
      const transmit = el("select");
      for (const [value, text] of [["default", "Передача: лише власник"], ["yes", "Передача: дозволено"], ["no", "Передача: заборонено"]]) {
        const option = el("option", "", text); option.value = value; transmit.append(option);
      }
      transmit.value = u.radio_transmit === true ? "yes" : u.radio_transmit === false ? "no" : "default";
      transmit.setAttribute("aria-label", `Передача для ${u.name}`);
      const save = el("button", "", "Зберегти");
      save.addEventListener("click", () => action(async () => {
        if (u.role === "admin" && (role.value !== "admin" || !enabled.checked)
            && !twice(save, "Забрати доступ адміністратора? Ще раз")) return;
        await request(`/api/users/${u.user_id}`, "PUT", { role: role.value, enabled: enabled.checked,
          display_name: name.value, notify_mode: mode.value, android_listen: android.checked,
          radio_transmit: transmit.value === "default" ? null : transmit.value === "yes",
          expected_version: u.version });
        await users(); note("Користувача збережено.");
      }));
      const cells = [el("td", "user-access"), who, el("td"), identities, el("td"), el("td"), el("td"), el("td")];
      cells[0].append(access); cells[2].append(name); cells[4].append(role); cells[5].append(mode);
      cells[6].append(air, transmit); cells[7].append(save, archive);
      cells.forEach((cell, i) => { cell.dataset.label = headers[i]; });
      row.append(...cells); table.append(row);
    }
    await loadTailscaleUsers(result.items, archived);
    connectedListeners();   // жива статистика не затримує збереження картки
  }

  function tailscaleListen(identity) {
    if (identity.owner) return el("span", "muted", "Власник");
    const button = el("button");
    button.type = "button";
    button.dataset.tailscaleListen = identity.tailscale_id;
    const update = () => {
      button.textContent = identity.listen ? "Відкликати доступ" : "Дозволити ефір";
      button.disabled = !identity.visible && !identity.listen;
    };
    update();
    button.addEventListener("click", () => action(async () => {
      const saved = await request(`/api/users/tailscale/${encodeURIComponent(identity.tailscale_id)}/listen`, "PUT",
        { enabled: !identity.listen, expected_version: identity.listen_version });
      identity.listen = saved.listen;
      identity.listen_version = saved.listen_version;
      update();
      note(saved.listen ? "Доступ до ефіру дозволено." : "Доступ до ефіру відкликано.");
    }));
    return button;
  }

  async function loadTailscaleUsers(accounts, archived) {
    const table = $("tailscale-users"), status = $("tailscale-users-status");
    const panel = $("tailscale-unlinked");
    panel.hidden = true;
    $("tailscale-list-title").textContent = archived ? "Архів профілів Tailscale" : "Неприв’язані профілі Tailscale";
    let result;
    try { result = await request("/api/users/tailscale"); }
    catch (error) {
      if (archived === $("users-archived").checked) { status.textContent = error.message; panel.hidden = archived; }
      return;
    }
    if (archived !== $("users-archived").checked) return;
    const unlinked = result.items.filter(identity => !identity.user_id && Boolean(identity.archived) === archived);
    panel.hidden = !unlinked.length;
    status.textContent = result.available ? "" : "Tailscale недоступний. Показано збережені профілі.";
    table.replaceChildren();
    const linked = new Map(Array.from($("users").querySelectorAll("[data-tailscale-for]"),
      cell => [cell.dataset.tailscaleFor, cell]));
    for (const cell of linked.values()) cell.replaceChildren();
    for (const identity of result.items) {
      const cell = linked.get(identity.user_id);
      if (!cell) continue;
      const entry = el("div", "small");
      const profile = el("div", "tailscale-profile-line");
      const login = el("span", "", identity.login); login.dataset.tailscaleLogin = "";
      profile.append(login);
      entry.append(profile);
      if (!archived) {
        const unlink = el("button", "tailscale-unlink", "×");
        unlink.type = "button";
        unlink.title = "Від’єднати профіль Tailscale";
        unlink.setAttribute("aria-label", `Від’єднати профіль Tailscale ${identity.login}`);
        unlink.dataset.tailscaleUnlink = identity.tailscale_id;
        unlink.addEventListener("click", () => action(async () => {
          await request(`/api/users/tailscale/${encodeURIComponent(identity.tailscale_id)}`, "PUT",
            { user_id: null, expected_version: identity.version });
          await loadTailscaleUsers(accounts, archived);
          note("Профіль Tailscale від’єднано.");
        }));
        profile.append(unlink);
      }
      let details = cell.querySelector("details");
      if (!details) { details = el("details"); details.append(el("summary", "", "Мережева прив’язка")); cell.append(details); }
      details.append(entry);
    }
    if (!unlinked.length) return;
    const options = new Map(accounts.map(u => [u.user_id, `${u.name} · ${u.user_id}`]));
    const head = el("tr");
    const headers = archived ? ["Tailscale", ""] : ["Tailscale", "Ефір", "Користувач Radio 345", ""];
    for (const label of headers) head.append(el("th", "", label));
    table.append(head);
    for (const identity of unlinked) {
      const row = el("tr"), who = el("td"), target = el("td"), controls = el("td");
      const listen = el("td");
      who.append(el("div", "", identity.name || identity.login));
      if (identity.name && identity.name !== identity.login) who.append(el("div", "muted small", identity.login));
      if (!identity.visible) who.append(el("div", "muted small", "Поза поточним списком Tailscale"));
      if (archived || !identity.owner) {
        const archive = el("button", "ghost", archived ? "Відновити" : "Прибрати з панелі");
        archive.dataset.tailscaleArchive = identity.tailscale_id;
        archive.addEventListener("click", () => {
          if (!archived && !twice(archive, "Прибрати й відкликати ефір? Ще раз")) return;
          action(async () => {
            await request(`/api/users/tailscale/${encodeURIComponent(identity.tailscale_id)}/archive`, "PUT",
              { archived: !archived, expected_version: identity.listen_version });
            await loadTailscaleUsers(accounts, archived);
            note(archived ? "Профіль відновлено. Ефір можна дозволити окремо." : "Профіль прибрано з панелі. Доступ відкликано.");
          });
        });
        controls.append(archive);
      }
      if (archived) {
        row.append(who, controls); table.append(row);
        continue;
      }
      listen.append(tailscaleListen(identity));
      const select = el("select"); select.setAttribute("aria-label", `Користувач Radio 345 для ${identity.login}`);
      const empty = el("option", "", "Без зв’язку"); empty.value = ""; select.append(empty);
      for (const [id, label] of options) {
        const option = el("option", "", label); option.value = id; select.append(option);
      }
      const save = el("button", "", "Зберегти зв’язок"); save.disabled = true;
      select.addEventListener("change", () => { save.disabled = !select.value; });
      save.addEventListener("click", () => action(async () => {
        await request(`/api/users/tailscale/${encodeURIComponent(identity.tailscale_id)}`, "PUT",
          { user_id: select.value || null, expected_version: identity.version });
        await loadTailscaleUsers(accounts, archived);
        note("Зв’язок Tailscale збережено.");
      }));
      target.append(select); controls.prepend(save); row.append(who, listen, target, controls); table.append(row);
    }
  }
  $("users-refresh").addEventListener("click", () => action(users));
  $("users-archived").addEventListener("change", () => users().catch(error => note(error.message)));
  $("new-user-role").addEventListener("change", () => {
    const mode = $("new-user-mode"), admin = $("new-user-role").value === "admin";
    for (const o of mode.options) o.disabled = o.value === "all" && !admin;
    if (mode.value === "all" && !admin) mode.value = "commands";
  });
  $("user-add").addEventListener("submit", event => { event.preventDefault(); action(async () => {
    const id = $("new-user-id").value.trim();
    if (!/^[1-9][0-9]{0,18}$/.test(id)) throw new Error("Telegram ID — лише цифри");
    await request(`/api/users/${id}`, "PUT", { role: $("new-user-role").value, enabled: true,
      display_name: $("new-user-name").value, notify_mode: $("new-user-mode").value, expected_version: null });
    $("new-user-id").value = ""; $("new-user-name").value = "";
    await users(); note(`Доступ для ${id} надано.`);
  }); });
  $("new-user-role").dispatchEvent?.(new Event("change"));

