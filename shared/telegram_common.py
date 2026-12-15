"""Спільна основа Telegram-бота: константи, HTTP-запити, текст і ролі.

Права й отримувачів визначає лише база користувачів; першого адміністратора
додає майстер (посилання з кодом, shared.bot_settings).
"""

import json
import logging
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlencode

import requests

from shared.diagnostics import error_kind, runtime
from shared.telegram_maintenance import managed_key
from shared.telegram_sync import remember_delivery
from shared.telegram_media_store import FIX_RE
from shared.user_notify_store import list_recipients, load_user_mode

MINIAPP_URL = "https://jackrv.github.io/radio/"
_API_URL = {"value": None, "at": 0.0}


def public_api_url(ttl_s=300):
    """Адреса API Mini App цього пристрою (Tailscale Funnel: https://<ім'я>.<мережа>.ts.net) або None."""
    now = time.monotonic()
    if not _API_URL["at"] or now - _API_URL["at"] > ttl_s:
        try:
            from shared.radio_stream import _tailscale_status
            name = ((_tailscale_status().get("Self") or {}).get("DNSName") or "").rstrip(".").lower()
        except Exception:
            name = ""
        _API_URL.update(value=f"https://{name}" if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", name) else _API_URL["value"],
                        at=now)
    return _API_URL["value"]


def miniapp_url(**params):
    """Сторінка Mini App з адресою API цього пристрою: кожен пристрій має свою, тож її несе посилання."""
    api = public_api_url()
    query = {**({"api": api} if api else {}), **params}
    return MINIAPP_URL + ("?" + urlencode(query) if query else "")
OGG_TIMEOUT_S = 30
_MODE_REPLIES = {
    "all": "📢 Режим сповіщень змінено: <b>ALL (Усі фрази)</b>",
    "watch": "👀 Режим сповіщень змінено: <b>WATCH (Лише список спостереження)</b>",
    "commands": "⚡️ Режим сповіщень змінено: <b>COMMANDS (Команди й позивні)</b>",
    "off": "🔕 Автоматичні сповіщення вимкнено.",
}
# Команди й текстові синоніми режимів (російські форми — вхідні дані користувачів).
MODE_COMMANDS = {
    alias: (mode, _MODE_REPLIES[mode])
    for mode, aliases in {
        "all": ("/all", "all", "все", "всі"),
        "watch": ("/watch", "watch", "вач", "спостереження"),
        "commands": ("/commands", "commands", "команды", "cmd", "команди"),
        "off": ("/off", "off", "/silent", "тихо", "тиша"),
    }.items()
    for alias in aliases
}
MODE_NAMES = {
    "all": "усі фрази", "watch": "список спостереження",
    "commands": "команди й позивні", "off": "вимкнено",
}
MODE_HELP = {
    "admin": "/all, /watch, /commands, /off",
    "editor": "/watch, /commands, /off",
    "viewer": "/watch, /commands, /off",
}
ROLE_LABELS = {"viewer": "спостерігач", "editor": "редактор", "admin": "адміністратор"}
# Без токена — кнопка старої версії: вважається застарілою.
ACCESS_CALLBACK_RE = re.compile(r"acc:(viewer|editor|reject):([1-9][0-9]{0,18})(?::([0-9a-f]{8}))?")

_delivery_trace = ContextVar("radio345_telegram_delivery", default={})


@contextmanager
def delivery_trace(*, notification=None, recipient=None, attempt=None,
                   queue_wait_s=None, audio_bytes=None, audio_duration_s=None):
    """Лише випадковий ID і технічні числа; контекст ізольований між потоками."""
    fields = dict(_delivery_trace.get())
    fields.update({key: value for key, value in {
        "notification": notification, "recipient": recipient, "attempt": attempt,
        "queue_wait_s": queue_wait_s, "audio_bytes": audio_bytes,
        "audio_duration_s": audio_duration_s,
    }.items() if value is not None})
    token = _delivery_trace.set(fields)
    try:
        yield
    finally:
        _delivery_trace.reset(token)


def current_notification():
    return _delivery_trace.get().get("notification")


class TelegramBase:
    def __init__(self, bot_token, sample_rate, db_path, log):
        self.recent_phrases_max = 200
        self.bot_token = bot_token
        self.sample_rate = sample_rate
        self.db_path = db_path
        self.api = f"https://api.telegram.org/bot{bot_token}" if bot_token else ""
        self.log = log
        self._updates_offset = None

    # ---------- HTTP ----------

    def _request(self, method, operation, **kwargs):
        started = time.monotonic()
        runtime.count(f"telegram.{operation}.attempts")
        outcome = "interrupted"
        api_result = "unverified"
        try:
            response = getattr(requests, method)(f"{self.api}/{operation}", **kwargs)
            status = response.status_code
            outcome = f"http_{status}" if type(status) is int else "unclassified"
            runtime.count(f"telegram.{operation}.{outcome}")
            if operation in ("sendVoice", "sendMessage") and status == 200:
                try:
                    payload = response.json()
                except ValueError:
                    runtime.count(f"telegram.{operation}.invalid_json")
                else:
                    if isinstance(payload, dict) and type(payload.get("ok")) is bool:
                        result = "api_confirmed" if payload["ok"] else "api_rejected"
                        api_result = "confirmed" if payload["ok"] else "rejected"
                        runtime.count(f"telegram.{operation}.{result}")
                        runtime.count(f"telegram.{result}")
            return response
        except requests.RequestException as exc:
            outcome = error_kind(exc)
            runtime.count(f"telegram.{operation}.{outcome}")
            if operation in ("sendVoice", "sendMessage"):
                runtime.count("telegram.delivery_uncertain")
            raise
        finally:
            elapsed = time.monotonic() - started
            runtime.observe(f"telegram.{operation}", elapsed)
            context = "".join(f" {key}={value}" for key, value in _delivery_trace.get().items())
            if operation in ("sendVoice", "sendMessage"):
                context += f" api_result={api_result}"
            # No caption, user IDs, token, file IDs, URL or exception message.
            logging.getLogger("radio.diagnostics").info(
                "TG_DIAG operation=%s outcome=%s elapsed_s=%.3f%s", operation, outcome, elapsed, context,
            )

    def send_text(self, text: str, reply_markup: str | None = None, parse_mode: str | None = "HTML", *, chat_id, fix_id=None):
        """Надсилає текст в особистий чат. True — Telegram прийняв повідомлення."""
        if not (self.bot_token and chat_id):
            return False
        data = {"chat_id": chat_id, "text": text[:4000]}
        if parse_mode is not None:
            data["parse_mode"] = parse_mode
        if reply_markup:
            data["reply_markup"] = reply_markup
        try:
            if managed_key.get() is not None:
                return self._managed_text(data, *managed_key.get())
            r = self._request("post", "sendMessage", data=data, timeout=15)
            r.raise_for_status()
            if fix_id:
                try:
                    remember_delivery(self.db_path, fix_id, r.json().get("result"), "text")
                except (sqlite3.Error, ValueError, AttributeError):
                    self.log.warning("Не вдалося зберегти адресу текстової копії Telegram")
            return True
        except (requests.RequestException, sqlite3.Error, ValueError) as e:
            self.log.error("Telegram (текст) не надіслано: %s", e)
            return False

    def _answer_callback(self, cq, text):
        try:
            self._request("post", "answerCallbackQuery",
                          data={"callback_query_id": cq.get("id"), "text": text}, timeout=15)
        except requests.RequestException:
            pass

    # ---------- Ролі з бази ----------

    @staticmethod
    def _private_sender(msg_or_cq, chat):
        """ID користувача, якщо це його особистий чат із ботом."""
        sender = msg_or_cq.get("from") or {}
        if chat.get("type") != "private":
            return None
        user_id = sender.get("id")
        if type(user_id) is not int or str(user_id) != str(chat.get("id")):
            return None
        return user_id

    def _user_state(self, user_id):
        """(роль, режим) активного користувача або None (також при помилці БД)."""
        try:
            return load_user_mode(self.db_path, int(user_id))
        except (sqlite3.Error, ValueError, TypeError):
            return None

    def _admin_chats(self):
        """Особисті чати всіх активних адміністраторів."""
        try:
            return [u["chat_id"] for u in list_recipients(self.db_path) if u["role"] == "admin"]
        except sqlite3.Error:
            return []

    # ---------- Клавіатури ----------

    def get_keyboard(self, fix_id=None):
        """Видалення та редактор Mini App (для фраз, які можна виправити)."""
        delete_data = f"del:{fix_id}" if fix_id and FIX_RE.fullmatch(fix_id) else "del"
        rows = [[{"text": "🗑 Видалити", "callback_data": delete_data}]]
        if fix_id is not None and (fix_id.startswith("db:") or re.fullmatch(r"mem:[0-9a-f]{32}", fix_id)):
            rows.append([{
                "text": "✏️ Виправити в редакторі",
                "web_app": {"url": miniapp_url(fix_id=fix_id)},
            }])
        return json.dumps({"inline_keyboard": rows})

    def keyboard_for(self, role, fix_id):
        """Кнопки за роллю: редактор Mini App — для admin/editor, видалення — для всіх."""
        if role in ("admin", "editor"):
            return self.get_keyboard(fix_id)
        delete_data = f"del:{fix_id}" if fix_id and FIX_RE.fullmatch(fix_id) else "del"
        return json.dumps({"inline_keyboard": [[{"text": "🗑 Видалити", "callback_data": delete_data}]]})

    def sync_menu_button(self):
        """Кнопка меню бота веде на Mini App цього пристрою; запит — лише коли адреса змінилася."""
        if not public_api_url():
            return   # адреси пристрою немає (Tailscale не під'єднано): кнопку меню не чіпаємо
        url = miniapp_url()
        if not self.api or getattr(self, "_menu_url", None) == url:
            return
        try:
            r = self._request("post", "setChatMenuButton", timeout=10, json={
                "menu_button": {"type": "web_app", "text": "Radio 345", "web_app": {"url": url}}})
            if r.status_code == 200:
                self._menu_url = url
        except requests.RequestException:
            pass

    def _miniapp_markup(self):
        return json.dumps({"inline_keyboard": [[
            {"text": "📻 Відкрити Radio 345", "web_app": {"url": miniapp_url()}},
        ]]})

    # ---------- Службові повідомлення ----------

    def notify_admin_async(self, text, delays=(0, 15, 60, 180)):
        """Службове повідомлення всім активним адміністраторам у фоні, з повторами.

        Після пробудження Mac мережа з’являється не одразу, тож надсилаємо
        кількома спробами й ніколи не блокуємо потік аудіо.
        """
        if not self.bot_token:
            return None

        def deliver():
            delivered = set()
            for delay in delays:
                if delay:
                    time.sleep(delay)
                # База може бути тимчасово недоступна; повторюємо перевірку,
                # але не надсилаємо за старими правами й не дублюємо успішні доставки.
                admins = self._admin_chats()
                if not admins:
                    continue
                for chat_id in admins:
                    if chat_id in delivered:
                        continue
                    state = self._user_state(chat_id)
                    if state is None or state[0] != "admin":
                        continue
                    try:
                        r = self._request("post", "sendMessage", data={
                            "chat_id": chat_id, "text": text[:4000], "parse_mode": "HTML",
                        }, timeout=15)
                        if r.status_code == 200:
                            delivered.add(chat_id)
                    except requests.RequestException:
                        pass
                if all(chat_id in delivered for chat_id in admins):
                    runtime.count("telegram.alert_sent")
                    return
            runtime.count("telegram.alert_failed")
            self.log.warning("Службове повідомлення адміністраторам не надіслано")

        thread = threading.Thread(target=deliver, name="telegram-alert", daemon=True)
        thread.start()
        return thread
