"""Бот окремою службою: черга від розпізнавання, надсилання й слухач."""
import logging
import os
import threading
import time
from types import SimpleNamespace

from server.bot_service import Bot, prune, wait_token
from shared.bot_outbox import MAX_AGE_S, BotSpool, SpoolTelegram, drain

LOG = logging.getLogger("test")


class FakeTelegram:
    def __init__(self, room=10):
        self.room, self.sent = room, []

    def outbox_full(self):
        return len(self.sent) >= self.room

    def notify(self, watch, to, frm, text, pcm, fix_id=None, recipients=(), commands_str=""):
        self.sent.append(("voice", watch, to, frm, text, pcm, fix_id, list(recipients), commands_str))
        return "id"

    def notify_admin_async(self, text):
        self.sent.append(("admin", text))


def spool_telegram(tmp_path):
    spool = BotSpool(tmp_path / "out")
    return spool, SpoolTelegram(spool, tmp_path / "missing.db", LOG)


def test_voice_goes_through_the_disk_queue_unchanged(tmp_path):
    spool, telegram = spool_telegram(tmp_path)
    people = [{"chat_id": 1, "role": "user", "mode": "all", "matches": {"all": True}}]
    assert telegram.notify("Подія", "Тест-1", "Тест-2", "Синтетичний текст", b"\x01\x02", fix_id="db:5",
                           recipients=people, commands_str="Команда")
    telegram.notify_admin_async("Службове")
    bot = FakeTelegram()
    assert drain(spool, bot, LOG) == 2 and spool.files() == []
    assert bot.sent == [("voice", "Подія", "Тест-1", "Тест-2", "Синтетичний текст", b"\x01\x02", "db:5", people, "Команда"),
                        ("admin", "Службове")]


def test_no_recipients_writes_nothing(tmp_path):
    spool, telegram = spool_telegram(tmp_path)
    assert telegram.notify("Ефір", "", "", "текст", b"\x00\x00") is None
    assert spool.files() == []


def test_full_bot_queue_keeps_the_rest_on_disk(tmp_path):
    spool, telegram = spool_telegram(tmp_path)
    for n in range(3):
        telegram.notify_admin_async(f"№{n}")
    bot = FakeTelegram(room=2)
    assert drain(spool, bot, LOG) == 2 and len(spool.files()) == 1
    bot.room = 10
    drain(spool, bot, LOG)
    assert [text for _, text in bot.sent] == ["№0", "№1", "№2"]


def test_stale_and_broken_messages_are_dropped(tmp_path):
    spool, _ = spool_telegram(tmp_path)
    spool.put({"kind": "admin", "text": "давнє"}, now=time.time() - MAX_AGE_S - 1)
    (spool.root / "00000000000000000001-bad.msg").write_bytes(b"\x05")
    bot = FakeTelegram()
    assert drain(spool, bot, LOG) == 0 and bot.sent == [] and spool.files() == []


def test_spool_files_are_private(tmp_path):
    spool, telegram = spool_telegram(tmp_path)
    telegram.notify_admin_async("x")
    assert os.stat(spool.files()[0]).st_mode & 0o777 == 0o600


def test_prune_keeps_fresh_messages(tmp_path):
    spool, telegram = spool_telegram(tmp_path)
    telegram.notify_admin_async("свіже")
    prune(spool)
    assert len(spool.files()) == 1
    prune(spool, now=time.time() + MAX_AGE_S + 5)
    assert spool.files() == []


def test_waits_for_a_token_and_stops_on_request():
    tokens, pruned = iter([None, None, "t"]), []
    assert wait_token(lambda: next(tokens), threading.Event(), lambda: pruned.append(1), wait_s=0) == "t"
    assert len(pruned) == 2
    stop = threading.Event()
    stop.set()
    assert wait_token(lambda: None, stop, lambda: None) is None


def test_bot_listener_is_restarted_after_it_dies():
    started = []
    service = SimpleNamespace(start_maintenance=lambda: None, callback_listener=lambda: started.append(1))
    bot = Bot(service, LOG)
    bot.tick()
    bot.thread.join(2)
    bot.tick()
    assert len(started) == 1, "не частіше ніж раз на 10 с"
    bot.next_start = 0
    bot.tick()
    bot.thread.join(2)
    assert len(started) == 2


def test_panel_merges_the_bot_snapshot(tmp_path):
    import json
    from server.api.panel.common import read_diagnostics
    asr, bot = tmp_path / "diagnostics.json", tmp_path / "diagnostics-bot.json"
    asr.write_text(json.dumps({"updated_at": time.time(), "counters": {"asr.ok": 3}, "gauges": {"workers.transcriber_alive": True}}))
    assert "workers.telegram_alive" not in read_diagnostics(asr)["gauges"], "бота не під'єднано — не тривога"
    bot.write_text(json.dumps({"updated_at": time.time(), "session_status": "running",
                               "counters": {"telegram.enqueued": 2, "asr.ok": 99}, "gauges": {"workers.telegram_alive": True}}))
    view = read_diagnostics(asr)
    assert view["counters"] == {"asr.ok": 3, "telegram.enqueued": 2} and view["gauges"]["workers.telegram_alive"] is True
    bot.write_text(json.dumps({"updated_at": time.time() - 600, "gauges": {"workers.telegram_alive": True}}))
    assert read_diagnostics(asr)["gauges"]["workers.telegram_alive"] is False, "давній знімок — бот зупинений"
