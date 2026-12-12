"""Шаблони ролей: розбір рядка, порядок, місця «…», «*», {Кому…} і перевірка на розмітці."""

import pytest

from shared.analyzer import fmt
from shared.callsigns import Callsigns
from shared.role_patterns import evaluate, match_roles, parse_role_pattern

CALLSIGNS = Callsigns.from_lines(["береза: 31 56 700 706", "клен: 15", "вишня"])


def roles(text, patterns=None):
    to, by, line = match_roles(text, CALLSIGNS, patterns)
    return fmt(to), fmt(by), line


def custom(*lines):
    return tuple((line, parse_role_pattern(line)) for line in lines)


@pytest.mark.parametrize("line, error", [
    ("посилку отримав", "потрібне місце"),
    ("{Хто} прийом", "невідоме місце"),
    ("{Від} 15", "числа"),
    ("{Кому} … *", "поспіль"),
])
def test_bad_lines_explain_themselves(line, error):
    with pytest.raises(ValueError, match=error):
        parse_role_pattern(line)


def test_first_matching_pattern_wins_and_none_means_all_recipients():
    patterns = custom("{Від} на звʼязку …", "{Кому} …")
    assert roles("Клен 15, на зв'язку, прийом", patterns) == ("", "клен 15", "{Від} на звʼязку …")
    assert roles("Клен 15, прийом", patterns) == ("клен 15", "", "{Кому} …")
    assert roles("Береза 31, клен 15", custom("{Від} …")) == ("береза 31, клен 15", "", None)


def test_ellipsis_allows_only_callsigns_already_placed():
    patterns = custom("{Від} {Ч} …")
    assert roles("Клен 15, 47 83, прийом / Клен 15, прийнято", patterns)[:2] == ("", "клен 15")
    assert roles("Клен 15, 47 83, береза 31, прийнято", patterns)[2] is None


def test_wildcards_stop_at_the_first_following_word():
    patterns = custom("{Кому…} я … {Від} *")
    assert roles("Береза 31, я Клен 15, прийом / Клен 15, я береза 31", patterns)[:2] == ("береза 31", "клен 15")


def test_same_callsign_is_never_both_roles():
    assert roles("Береза 700, я Береза 700, прийом", custom("{Кому…} я … {Від} *"))[2] is None


def test_sender_with_number_slot():
    patterns = custom("{Кому} {Від№} …")
    assert roles("Береза 31, клен 15, прийом", patterns)[:2] == ("береза 31", "клен 15")
    assert roles("Береза 31, вишня, прийом", patterns)[2] is None


def test_evaluate_counts_labelled_roles_before_and_after():
    rows = [("r1", "Клен 15, посилку не отримав", "", "клен 15"), ("r2", "Береза 31, клен 15, прийом", "береза 31", "клен 15")]
    result = evaluate(rows, CALLSIGNS, ["{Від} посилку не отримав …", "{Кому} {Від№} …"], ["{Кому} {Від№} …"])
    assert result["before"] == {"recipient": 2, "sender": 2} and result["after"] == {"recipient": 1, "sender": 1}
    assert (result["changed"], result["better"], result["worse"]) == (1, 0, 1)
    assert result["examples"][0]["id"] == "r1" and result["examples"][0]["before"] == "кому: — · від: клен 15"
