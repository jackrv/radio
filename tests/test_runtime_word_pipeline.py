import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from shared.callsigns import Callsigns
from server.transcriber_factory import build_transcriber
from shared.event_store import init_db as init_event_db
from shared.word_store import init_word_db, save_word_feedback


DICTIONARY = ["вишня: 700 720", "кобза: 110 112", "віра: 68"]


@pytest.fixture
def db_path(tmp_path):
    import sqlite3
    from shared.dictionary_store import init_db as init_dictionary_db
    path = tmp_path / "runtime.db"
    init_event_db(path)
    init_word_db(path)
    # Словники в тій самій SQLite: за ними класифікуються нові голоси.
    init_dictionary_db(path)
    with sqlite3.connect(path) as db:
        db.executemany("INSERT INTO dictionary_entries (dictionary_type, line_number, raw_line) VALUES ('callsigns', ?, ?)",
                       list(enumerate(DICTIONARY, 1)))
    return path


def make_worker(db_path):
    import config as real_config
    # Справжні значення config.py (єдине джерело), лише потрібні тесту — замінено.
    base = {key: getattr(real_config, key) for key in dir(real_config) if key.isupper()}
    config = SimpleNamespace(**{**base, "DB_PATH": str(db_path),
                                "MODEL_REPO": "unused", "LANGUAGE": "uk", "SR": 16000, "SHORT_GARBAGE": set(),
                                "LOG_CALLSIGNS_ONLY": True, "MIN_RMS": 0.02, "NORMALIZE": True, "DEBUG_RMS": False,
                                "BLACKLIST": (), "WHISPER_PROMPT_DAILY_CODE": False,
                                "NOTIFICATION_SOUNDS_DIR": db_path.parent / "no-samples","RECORDINGS_DIR":db_path.parent/'recordings'})

    callsigns = Callsigns.from_lines(DICTIONARY)

    empty = Callsigns.from_lines([])

    cooldown = SimpleNamespace(
        fresh=lambda key: True,
        rollback=lambda key: None,
    )

    return build_transcriber(
        config=config,
        segments=Mock(),
        callsigns=callsigns,
        commands=empty,
        watch=empty,
        prompt="",
        telegram_service=Mock(),
        cooldown=cooldown,
        log=logging.getLogger("test_runtime_words"),
    )


def teach_lipka(db_path):
    save_word_feedback(
        db_path, "db:1",
        "Калиниця 700", "Вишня 700",
    )
    save_word_feedback(
        db_path, "db:2",
        "Калиниця 720", "Вишня 720",
    )


def test_runtime_uses_word_rules(db_path):
    teach_lipka(db_path)
    worker = make_worker(db_path)

    assert worker.process_text(
        "Калиниця 700, на связи"
    ) == "Вишня 700, на связи"


def test_invalid_number_is_unchanged(db_path):
    teach_lipka(db_path)
    worker = make_worker(db_path)

    assert worker.process_text(
        "Калиниця 999"
    ) == "Калиниця 999"


def test_live_chain_never_calls_a_language_model(db_path, monkeypatch):
    import shared.correction
    monkeypatch.setattr(shared.correction, "build_llm_corrector", lambda *a: pytest.fail("Qwen — лише в лабораторії"))
    assert make_worker(db_path).process_text("Вира 68") == "Вира 68"
