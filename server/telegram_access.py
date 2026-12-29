"""/start, заявки на доступ, рішення адміністратора й особисті режими в Telegram."""

import html
import json
import sqlite3

import requests

from server import miniapp_tunnel, panel_access
from shared import android_enrollment, telegram_common
from shared.radio_access import ANDROID_CONNECT_PATH

from server.access_requests import (
    mark_undelivered, profile_of, register_request, request_token, resolve_request,
)
from shared.telegram_common import (
    ACCESS_CALLBACK_RE, MODE_COMMANDS, MODE_HELP, MODE_NAMES, ROLE_LABELS,
)
from shared.user_notify_store import apply_telegram_user_mode, save_user_mode


PANEL_TTL_S = 600   # повідомлення з ключем панелі прибирається само


class AccessMixin:
    def _access_markup(self, user_id):
        markup = self._miniapp_markup()
        settings = android_enrollment.configuration(self.db_path)
        if settings is None:
            return markup
        address = settings[0] or self._funnel_address()
        if not address:
            self.log.warning("Кнопки «Підключити Android» немає: адреса Funnel недоступна (Система → Mini App)")
            return markup
        try:
            token = android_enrollment.issue(self.db_path, user_id)
        except sqlite3.Error:
            self.log.warning("Не вдалося видати код підключення Android")
            return markup
        if not token:
            return markup
        buttons = json.loads(markup)
        buttons["inline_keyboard"].extend([
            [{"text": "📱 Підключити Android", "url": f"{address}{ANDROID_CONNECT_PATH}#{token}"}],
        ])
        return json.dumps(buttons)

    @staticmethod
    def _funnel_address():
        """Адреса API цього пристрою, лише якщо вона справді відкрита в інтернет."""
        url = telegram_common.public_api_url()
        return url if url and miniapp_tunnel.funnel_open(url) else None

    def _mode_hint(self, user_id, role):
        state = self._user_state(user_id)
        current = f"Ваш режим сповіщень: {MODE_NAMES[state[1]]}. " if state else ""
        ideas = " Ідеї: /idea текст або «Ідея» й наступне повідомлення; скасувати — /cancel." if role == "admin" else ""
        if role == "admin":
            ideas += " Панель керування: /panel."
        return f"{current}Змінити: {MODE_HELP.get(role, MODE_HELP['viewer'])}.{ideas}"

    # ---------- /start ----------

    def _handle_start(self, msg):
        """Обробляє /start в особистому чаті. Повертає True, якщо це був /start."""
        words = (msg.get("text") or "").split()
        if not words or words[0].split("@", 1)[0].lower() != "/start":
            return False
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        if chat.get("type") != "private" or type(sender.get("id")) is not int or sender["id"] != chat.get("id"):
            return False

        user_chat = chat["id"]

        def reply(text, **kwargs):
            delivered = self.send_status(text, chat_id=user_chat, fresh=True, **kwargs)
            if delivered:
                self.clean_command(msg)
            else:
                # Не прибираємо /start, якщо відповідь не підтверджена.
                self.log.warning("Відповідь на /start не підтверджена; команду залишено в чаті")
            return delivered

        # Перший адміністратор із майстра: /start <одноразовий код>, поки адміністратора немає.
        if len(words) > 1:
            from shared.bot_settings import claim_admin
            if claim_admin(self.db_path, sender["id"], words[1]):
                self.log.info("Перший адміністратор зареєстрований через майстер")
                try:
                    from server.management.users import link_tailnet_owner
                    link_tailnet_owner(self.db_path, sender["id"])
                except Exception:
                    self.log.warning("Не вдалося зв’язати адміністратора з профілем Tailscale власника", exc_info=True)
                reply("✅ Ви — адміністратор Radio 345. Запити на доступ нових користувачів надходитимуть сюди.\n"
                      "Посилання на панель із ключем — /panel.",
                      reply_markup=self._access_markup(user_chat))
                return True

        state, role = register_request(self.db_path, sender)
        if state == "member":
            extra = "\nЗапити на доступ нових користувачів надходитимуть сюди." if role == "admin" else ""
            reply(
                f"✅ У вас є доступ до Radio 345 (роль: {ROLE_LABELS.get(role, role)}).\n"
                + self._mode_hint(user_chat, role) + extra,
                reply_markup=self._access_markup(user_chat),
            )
        elif state == "new":
            if self._notify_access_request(sender):
                reply(
                    "📨 Запит на доступ надіслано адміністратору. "
                    "Щойно його розглянуть, ви отримаєте повідомлення.",
                )
            else:
                # Картку не доставлено: наступний /start надішле її знову, без доби очікування.
                mark_undelivered(self.db_path, sender["id"])
                state = "undelivered"
                reply(
                    "⚠️ Не вдалося передати запит адміністратору. Спробуйте /start трохи пізніше.",
                )
        elif state == "pending":
            reply("⏳ Запит уже надіслано. Очікуйте рішення адміністратора.")
        elif state == "rejected":
            reply("Адміністратор поки не надав доступ.")
        else:
            self.log.warning("Забагато нерозглянутих запитів на доступ; новий запит не надіслано")
            reply("Зараз забагато запитів. Спробуйте пізніше.")
        self.log.info("Запит доступу через /start: %s", state)
        return True

    # ---------- Картки заявок ----------

    @staticmethod
    def _access_card(user_id, name, username):
        lines = ["👤 <b>Запит на доступ до Radio 345</b>"]
        lines.append(f"Ім’я: {html.escape(name) if name else '—'}")
        if username:
            lines.append(f"Username: @{html.escape(username)}")
        lines.append(f"Telegram ID: <code>{user_id}</code>")
        return "\n".join(lines)

    def _notify_access_request(self, sender):
        """Картка всім активним адміністраторам. True — доставлено хоча б одному."""
        name, username = profile_of(sender)
        user_id = sender["id"]
        suffix = f"{user_id}:{request_token(self.db_path, user_id) or ''}"
        markup = json.dumps({"inline_keyboard": [
            [
                {"text": "✅ Дозволити", "callback_data": f"acc:viewer:{suffix}"},
            ],
            [{"text": "✖️ Відхилити", "callback_data": f"acc:reject:{suffix}"}],
        ]})
        card = self._access_card(user_id, name, username)
        delivered = False
        for admin_chat in self._admin_chats():
            delivered = self.send_status(card, reply_markup=markup, chat_id=admin_chat, slot=f"access:{user_id}") or delivered
        return delivered

    def _handle_access_decision(self, cq, chat_id, msg_id, data):
        match = ACCESS_CALLBACK_RE.fullmatch(data)
        actor = (cq.get("from") or {}).get("id")
        if not match or type(actor) is not int:
            self._answer_callback(cq, "Некоректний запит")
            return
        action, user_id, token = match.group(1), int(match.group(2)), match.group(3) or ""
        try:
            result = resolve_request(
                self.db_path, actor, user_id, None if action == "reject" else action, token=token,
            )
        except PermissionError:
            self._answer_callback(cq, "Лише адміністратор може надавати доступ")
            return

        status, role = result["status"], ROLE_LABELS.get(result["role"], result["role"])
        outcome = {
            "granted": f"✅ Доступ надано: {role}",
            "already": f"ℹ️ Доступ уже є: {role}",
            "admin": "ℹ️ Це адміністратор; роль змінюється лише в Mini App",
            "rejected": "✖️ Запит відхилено",
            "stale": "ℹ️ Запит уже розглянуто або він застарів; змін не внесено",
        }[status]
        card = self._access_card(user_id, result["telegram_name"], result["username"])
        try:
            # Без reply_markup Telegram прибирає кнопки: рішення не натиснуть удруге.
            self._request("post", "editMessageText", data={
                "chat_id": chat_id, "message_id": msg_id,
                "text": f"{card}\n\n<b>{outcome}</b>", "parse_mode": "HTML",
            }, timeout=15)
        except requests.RequestException as exc:
            self.log.warning("Не вдалося оновити картку запиту доступу: %s", type(exc).__name__)
        self._answer_callback(cq, outcome.split(" ", 1)[1])

        if status not in ("stale", "admin"):
            self.finish_access_cards(user_id)
        if status == "granted":
            self.send_status(
                f"✅ Адміністратор надав вам доступ до Radio 345 (роль: {role}).\n"
                "Голосові повідомлення ефіру надходитимуть у цей чат.\n"
                + self._mode_hint(user_id, result["role"]),
                reply_markup=self._access_markup(user_id), chat_id=user_id,
            )
        elif status == "rejected":
            self.send_status("Адміністратор не надав доступ до Radio 345.", chat_id=user_id)
        self.log.info("Рішення щодо запиту доступу: %s", status)

    # ---------- Панель ----------

    def _handle_panel_command(self, msg):
        """/panel — кнопка входу в панель; лише активному адміністратору в його особистому чаті."""
        words = (msg.get("text") or "").split()
        if not words or words[0].split("@", 1)[0].lower() != "/panel":
            return False
        user_id = self._private_sender(msg, msg.get("chat") or {})
        state = self._user_state(user_id) if user_id is not None else None
        if state is None or state[0] != "admin":
            return True
        link = panel_access.panel_link()
        if link:
            text = ("🔑 Вхід у панель. Відкривайте з пристрою, де ввімкнено ваш Tailscale; інших панель не пустить.\n"
                    "У кнопці ключ — не пересилайте. Повідомлення зникне за 10 хвилин.")
            extra = {"reply_markup": json.dumps({"inline_keyboard": [[{"text": "Відкрити панель", "url": link}]]})}
        else:
            text, extra = "Панель зараз недоступна: вона ще не запускалась або Tailscale не під'єднано.", {}
        self.send_status(text, chat_id=user_id, slot="panel", ttl=PANEL_TTL_S, fresh=True, **extra)
        self.log.info("Відповідь на /panel надіслано адміністратору")
        return True

    # ---------- Особисті режими ----------

    def _handle_user_mode_command(self, msg, update_id):
        """/all, /watch, /commands, /off активного користувача. True — повідомлення оброблено."""
        text = (msg.get("text") or "").strip().lower()
        if text not in MODE_COMMANDS:
            return False
        user_id = self._private_sender(msg, msg.get("chat") or {})
        if user_id is None:
            return True
        state = self._user_state(user_id)
        if state is None:
            # Сторонніх і відключених ігноруємо мовчки; доступ просять через /start.
            return True

        mode, response = MODE_COMMANDS[text]
        try:
            if type(update_id) is int:
                applied = apply_telegram_user_mode(self.db_path, user_id, update_id, mode)
            else:
                save_user_mode(self.db_path, user_id, mode)
                applied = True
        except PermissionError:
            self.send_status(
                "⛔️ Режим /all доступний лише адміністратору. "
                f"Доступні режими: {MODE_HELP.get(state[0], MODE_HELP['viewer'])}.",
                chat_id=user_id,
            )
            return True
        except LookupError:
            # Користувача відключили між перевіркою й записом.
            return True
        if not applied:
            self.log.info("Повторну Telegram-команду %s пропущено", update_id)
            return True
        self.log.info("Особистий режим користувача змінено на: %s", mode)
        from server.user_activity import record as record_activity
        record_activity(self.db_path, user_id, "mode", mode, {"via": "bot"})
        self.send_status(response, reply_markup=self._miniapp_markup(), chat_id=user_id)
        return True
