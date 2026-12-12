from unittest.mock import Mock

from server.event_processor import EventProcessor
from shared.miniapp_correction_editor import load_edit_draft
from shared.event_store import (
    init_db,
    save_event,
)


def test_editor_draft_returns_whisper_original(tmp_path):
    path = str(tmp_path / "events.db")
    init_db(path)

    event_id = save_event(
        "вишня 700", "", "", "",
        "Вишня 700, прийом",
        path,
        raw_text="Вішня 700, прийом",
    )

    assert load_edit_draft(path, f"db:{event_id}")["original_text"] == (
        "Вішня 700, прийом"
    )

    old_id = save_event(
        "кобза 110", "", "", "",
        "Кобза 110", path,
    )

    assert load_edit_draft(path, f"db:{old_id}")["original_text"] == "Кобза 110"


def test_event_processor_registers_whisper_original():
    callsigns = Mock()
    callsigns.find.return_value = [("вишня", "700", 0)]
    callsigns.matches.return_value = []

    commands = Mock()
    commands.find.return_value = []

    watch = Mock()
    watch.find.return_value = []

    telegram = Mock()
    telegram.register_phrase_for_fix.return_value = "db:21"

    processor = EventProcessor(
        callsigns=callsigns,
        commands=commands,
        watch=watch,
        short_garbage=set(),
        save_event=Mock(return_value=21),
        telegram_service=telegram,
        fresh=lambda _: True,
        select_recipients=lambda wants: [{"chat_id": 1, "role": "admin", "mode": "all"}],
        db_path="unused-test.db",
        log_callsigns_only=True,
        log=Mock(),
    )

    processor.process(
        "Вишня 700, прийом",
        b"audio",
        raw_text="Вішня 700, прийом",
    )

    telegram.register_phrase_for_fix.assert_called_once_with(
        "Вішня 700, прийом", 21
    )

    assert telegram.notify.call_args.args[3] == (
        "Вишня 700, прийом"
    )
