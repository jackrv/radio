import pytest

from shared.number_words import digits_to_words, number_to_words, words_to_digits


@pytest.mark.parametrize("group, words", [
    ("0", "нуль"), ("7", "сім"), ("11", "одинадцять"), ("69", "шістдесят дев'ять"), ("40", "сорок"),
    ("700", "сімсот"), ("956", "дев'ятсот п'ятдесят шість"), ("113", "сто тринадцять"),
    ("105", "сто п'ять"), ("07", "нуль сім"), ("1234", "один два три чотири"),
])
def test_number_to_words(group, words):
    assert number_to_words(group) == words


def test_round_trip_keeps_groups_punctuation_and_other_words():
    text = "Вишня 0 42, Вишня 0 42, я Клен 700, Дуб 47 83, прийом"
    spoken = digits_to_words(text)
    assert spoken == ("Вишня нуль сорок два, Вишня нуль сорок два, я Клен сімсот, "
                      "Дуб сорок сім вісімдесят три, прийом")
    assert words_to_digits(spoken) == text


def test_reverse_accepts_model_spelling_variants():
    assert words_to_digits("Дуб сорок сім Вісімдесят три") == "Дуб 47 83"
    assert words_to_digits("дві тисячі") == "2 тисячі"


def test_punctuation_breaks_a_group():
    assert words_to_digits("сімсот, тринадцять") == "700, 13"
    assert words_to_digits("сімсот тринадцять") == "713"
    assert words_to_digits("нуль сорок два") == "0 42"


def test_text_without_numbers_is_unchanged():
    assert words_to_digits("прийнято, прийом") == "прийнято, прийом"
    assert digits_to_words("прийнято, прийом") == "прийнято, прийом"
