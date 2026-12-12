"""Службові слова: один редагований список для шаблонів, навчених правил, регістру й аліасів."""
import sqlite3

import pytest

import shared.service_words as sw
import shared.text_lists as text_lists
from shared.dictionary_store import init_db as init_dictionary_db
from shared.text_lists import check_list, parse
from shared.word_rule_validation import classify_pair


@pytest.fixture(autouse=True)
def restore_words():
    saved = sw.WORDS
    yield
    sw.WORDS = saved
    text_lists._synced = None


def test_default_list_has_the_old_protected_words():
    assert {"прийом", "прийнято", "я", "на", "чую", "посилку", "четвірку", "звязок"} <= sw.WORDS
    assert sw.is_service("Звʼязок") and sw.is_service("ПРИЙОМ")
    assert not sw.is_service("прием"), "російський варіант не захищено: шаблони пишуть його як «прийом»"


def test_parse_splits_rows_into_words_and_reports_bad_rows():
    words, errors = parse("service_words", [(1, "прийом, Прийнято;  я"), (2, "так, 42"), (3, "я, ні")])
    assert words == ["прийом", "прийнято", "я", "ні"]
    assert errors == ["Рядок 2: службові слова без чисел"]


def test_configure_changes_protection_live():
    sw.configure_service_words(["прийом, я"])
    assert sw.is_service("я") and not sw.is_service("чую")
    assert classify_pair("чую вас", "чуєте вас", frozenset())[1] != "service_word"
    sw.configure_service_words(["чую"])
    assert classify_pair("чую вас", "чуєте вас", frozenset()) == ("excluded", "service_word")


def test_dictionary_name_is_not_a_service_word(tmp_path):
    path = tmp_path / "lists.db"
    init_dictionary_db(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO dictionary_entries (dictionary_type, line_number, raw_line) VALUES ('callsigns', 1, 'калина: 700')")
    result = check_list(path, "service_words", [{"raw_line": "прийом, калина", "enabled": True}])
    assert result["errors"] and "калина" in result["errors"][0]


def test_formatted_text_lowercases_configured_words():
    from shared.callsigns import Callsigns
    from shared.transcript_format import tidy_text
    callsigns, commands = Callsigns.from_lines(["калина: 700"]), Callsigns.from_lines([])
    sw.configure_service_words(["прийом"])
    assert tidy_text("Калина 700, Чую, Прийом", callsigns, commands).endswith("Чую, прийом")
    sw.configure_service_words(["прийом, чую"])
    assert tidy_text("Калина 700, Чую, Прийом", callsigns, commands).endswith("чую, прийом")
