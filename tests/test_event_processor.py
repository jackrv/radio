from unittest.mock import Mock

from server.event_processor import EventProcessor


class FakeDictionary:
    def __init__(self, items):
        self.items = items
        self.names = []
        self.numbers, self.any_number, self.standalone = {}, set(), set()

    def find(self, text):
        return self.items.get(text, [])

    def matches(self, text):
        return []

    def name_of(self, word):
        return None


def make_processor(
    mode="all",
    callsigns=None,
    commands=None,
    watch=None,
    short_garbage=None,
    log_callsigns_only=True,
    fresh=None,
    rollback=None,
):
    callsigns = callsigns or FakeDictionary({})
    commands = commands or FakeDictionary({})
    watch = watch or FakeDictionary({})

    save_event = Mock(return_value=42)
    telegram = Mock()
    telegram.register_phrase_for_fix.return_value = "fix123"
    log = Mock()

    processor = EventProcessor(
        callsigns=callsigns,
        commands=commands,
        watch=watch,
        short_garbage=short_garbage or set(),
        save_event=save_event,
        telegram_service=telegram,
        fresh=fresh or Mock(return_value=True),
        rollback=rollback,
        select_recipients=lambda wants: [
            {"chat_id": 1, "role": "admin", "mode": mode}
        ] if mode != "off" and wants(mode) else [],
        db_path="test.db",
        log_callsigns_only=log_callsigns_only,
        log=log,
    )

    return processor, save_event, telegram, log


def test_all_mode_sends_notification():
    processor, save_event, telegram, _ = make_processor()

    processor.process("Обычная фраза", b"pcm")

    telegram.register_phrase_for_fix.assert_called_once_with(
        "Обычная фраза", None
    )
    telegram.notify.assert_called_once_with(
        "Ефір", "", "", "Обычная фраза", b"pcm", fix_id="fix123",
        recipients=[{"chat_id": 1, "role": "admin", "mode": "all"}], commands_str="",
    )
    save_event.assert_not_called()


def test_rejected_notification_is_not_logged_as_queued():
    processor, _, telegram, log = make_processor()
    telegram.notify.return_value = None
    processor.process("Обычная фраза", b"pcm")
    telegram.notify.assert_called_once()
    log.info.assert_not_called()


def test_queue_log_contains_the_accepted_notification_id():
    processor, _, telegram, log = make_processor()
    telegram.notify.return_value = "0123456789abcdef"
    processor.process("Обычная фраза", b"pcm")
    message = log.info.call_args.args[0] % log.info.call_args.args[1:]
    assert "черга Telegram" in message and "notification=0123456789abcdef" in message


def test_watch_mode_notifies_only_watch_matches():
    watch = FakeDictionary({"Наблюдаемая фраза": [("наблюдение", None, None)]})
    processor, _, telegram, _ = make_processor(
        mode="watch",
        watch=watch,
    )

    processor.process("Обычная фраза", b"pcm")
    telegram.notify.assert_not_called()

    processor.process("Наблюдаемая фраза", b"pcm")
    telegram.notify.assert_called_once()


def test_commands_mode_notifies_on_command():
    commands = FakeDictionary({"Команда": [("команда", None, None)]})
    processor, _, telegram, _ = make_processor(
        mode="commands",
        commands=commands,
    )

    processor.process("Обычная фраза", b"pcm")
    telegram.notify.assert_not_called()

    processor.process("Команда", b"pcm")
    telegram.notify.assert_called_once()


def test_event_is_saved_and_id_passed_to_telegram():
    commands = FakeDictionary({"Команда": [("команда", None, None)]})
    processor, save_event, telegram, _ = make_processor(
        commands=commands,
    )

    processor.process("Команда", b"pcm")

    save_event.assert_called_once_with(
        "", "команда", "", "", "Команда", "test.db"
    )
    telegram.register_phrase_for_fix.assert_called_once_with(
        "Команда", 42
    )


def test_database_and_telegram_have_separate_cooldowns():
    commands = FakeDictionary({"Команда": [("команда", None, None)]})
    fresh = Mock(side_effect=lambda key: key[0] == "tg")

    processor, save_event, telegram, _ = make_processor(
        commands=commands,
        fresh=fresh,
    )

    processor.process("Команда", b"pcm")

    save_event.assert_not_called()
    telegram.notify.assert_called_once()
    assert fresh.call_args_list[0].args == (("db", "", "команда"),)
    assert fresh.call_args_list[1].args == (("tg", "Команда"),)


def test_short_garbage_is_discarded():
    processor, save_event, telegram, log = make_processor(
        short_garbage={"мусор"},
    )

    processor.process("мусор", b"pcm")

    save_event.assert_not_called()
    telegram.notify.assert_not_called()
    log.info.assert_called_once()


def test_callsign_is_not_saved_when_logging_disabled():
    callsigns = FakeDictionary({"Позывной": [("позывной", None, None)]})
    processor, save_event, _, _ = make_processor(
        callsigns=callsigns,
        log_callsigns_only=False,
    )

    processor.process("Позывной", b"pcm")

    save_event.assert_not_called()


def test_sqlite_error_does_not_block_telegram():
    commands = FakeDictionary({
        "Команда": [("команда", None, None)]
    })

    processor, save_event, telegram, log = make_processor(
        commands=commands
    )

    save_event.side_effect = RuntimeError(
        "SQLite database is locked"
    )

    # Помилка SQLite не должна прерывать обработку события.
    processor.process("Команда", b"pcm")

    save_event.assert_called_once()

    # Событие не сохранилось, поэтому event_id отсутствует.
    telegram.register_phrase_for_fix.assert_called_once_with(
        "Команда", None
    )

    # Telegram должен получить уведомление.
    telegram.notify.assert_called_once_with(
        "Ефір", "", "", "Команда", b"pcm", fix_id="fix123",
        recipients=[{"chat_id": 1, "role": "admin", "mode": "all"}], commands_str="команда",
    )

    # Помилка SQLite должна попасть в журнал.
    log.exception.assert_called_once()


def test_telegram_error_does_not_affect_sqlite():
    commands = FakeDictionary({
        "Команда": [("команда", None, None)]
    })

    processor, save_event, telegram, log = make_processor(
        commands=commands
    )

    telegram.notify.side_effect = RuntimeError(
        "Telegram connection error"
    )

    # Помилка Telegram не должна выходить из EventProcessor.
    processor.process("Команда", b"pcm")

    # Запись в SQLite должна быть выполнена.
    save_event.assert_called_once_with(
        "", "команда", "", "", "Команда", "test.db"
    )

    telegram.register_phrase_for_fix.assert_called_once_with(
        "Команда", 42
    )

    telegram.notify.assert_called_once()

    # Помилка Telegram должна попасть в журнал.
    log.exception.assert_called_once()


def test_sqlite_failure_allows_immediate_retry(monkeypatch):
    from server.cooldown import Cooldown
    import server.cooldown as cooldown_module

    # Фиксируем время: между попытками не прошло ни секунды.
    monkeypatch.setattr(
        cooldown_module.time,
        "monotonic",
        lambda: 100.0,
    )

    cooldown = Cooldown(3.0)

    commands = FakeDictionary({
        "Команда": [("команда", None, None)]
    })

    processor, save_event, telegram, log = make_processor(
        mode="watch",
        commands=commands,
        fresh=cooldown.fresh,
        rollback=cooldown.rollback,
    )

    # Первая запись завершится ошибкой, вторая должна пройти.
    save_event.side_effect = [
        RuntimeError("SQLite database is locked"),
        42,
    ]

    processor.process("Команда", b"pcm")
    processor.process("Команда", b"pcm")

    assert save_event.call_count == 2
    log.exception.assert_called_once()
    telegram.notify.assert_not_called()


def test_bare_callsign_without_number_is_not_an_event():
    from shared.callsigns import Callsigns
    callsigns = Callsigns.from_lines(["дуб", "вишня: 210"])
    for text in ("Дуб", "дуб, дуб."):
        processor, save_event, telegram, log = make_processor(callsigns=callsigns)
        processor.process(text, b"pcm")
        save_event.assert_not_called()
        telegram.notify.assert_not_called()
        assert "лише позивний без номера" in log.info.call_args[0][0]
    # Будь-що, крім самого позивного, лишає подію.
    for text in ("Дуб, прийом", "Вишня 210", "Дуб 5", "Дуб шість"):
        processor, save_event, telegram, _ = make_processor(callsigns=callsigns)
        processor.process(text, b"pcm")
        assert save_event.called or telegram.notify.called, text


def test_bare_callsign_with_command_or_watch_word_stays():
    from shared.callsigns import Callsigns
    callsigns = Callsigns.from_lines(["дуб"])
    commands = Callsigns.from_lines(["дуб"])
    processor, save_event, _, _ = make_processor(callsigns=callsigns, commands=commands)
    processor.process("Дуб", b"pcm")
    save_event.assert_called_once()
    # Позивний без номера в списку /watch — подія й сповіщення режиму «watch».
    watch = Callsigns.from_lines(["дуб"])
    processor, save_event, telegram, _ = make_processor(mode="watch", callsigns=callsigns, watch=watch)
    processor.process("Дуб", b"pcm")
    save_event.assert_called_once()
    telegram.notify.assert_called_once()
    # «дуб: *» — лише з номером; сам позивний так і лишається відкинутим.
    processor, save_event, telegram, _ = make_processor(callsigns=callsigns, watch=Callsigns.from_lines(["дуб: *"]))
    processor.process("Дуб", b"pcm")
    save_event.assert_not_called()
    telegram.notify.assert_not_called()


def test_event_and_message_ids_are_noted_for_the_archive():
    from shared.recording_trace import _trace

    processor, _, telegram, _ = make_processor(
        mode="commands",
        commands=FakeDictionary({"Злива 42 42": [("злива", "4242", 100)]}),
    )
    telegram.register_phrase_for_fix.return_value = "db:42"
    trace = {}
    token = _trace.set(trace)
    try:
        processor.process("Злива 4242", b"pcm")
    finally:
        _trace.reset(token)
    assert trace["fix_id"] == "db:42"


def test_annotate_notes_roles_and_text_without_event_telegram_or_stream():
    from shared import recording_trace
    from shared.callsigns import Callsigns, command_dictionary
    processor, save_event, telegram, *_ = make_processor(
        callsigns=Callsigns.from_lines(["клен 48"]), commands=command_dictionary(["грім 022"]))
    trace = {}
    token = recording_trace._trace.set(trace)
    try:
        analysis = processor.annotate("Клен 48, грімна 22, прийом")
    finally:
        recording_trace._trace.reset(token)
    assert trace["roles_parsed"] is True and "клен 48" in trace["predicted_recipient"].lower()
    assert trace["final_text"] == analysis.text and "ГРІМ 0 22" in analysis.text
    save_event.assert_not_called()
    telegram.notify.assert_not_called()
    processor.fresh.assert_not_called()


def test_ptt_signal_makes_its_callsign_the_sender():
    from shared.callsigns import Callsigns
    processor, save_event, _, _ = make_processor(callsigns=Callsigns.from_lines(["вишня: 210"]))
    processor.process("Вишня 210", b"pcm", signal="ptt")
    args = save_event.call_args[0]
    assert (args[2], args[3]) == ("", "вишня 210"), "тангента — власна передача: «від», не «кому»"
    processor, save_event, _, _ = make_processor(callsigns=Callsigns.from_lines(["вишня: 210"]))
    processor.process("Вишня 210", b"pcm")
    assert save_event.call_args[0][2] == "вишня 210", "звичайна фраза з одним позивним — як і раніше «кому»"
