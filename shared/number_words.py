"""Числа словами ↔ цифрами для еталонів навчання tiny і її виходу.

Кожне двоцифрове число — окремий токен Whisper, тому модель, що пише цифри, мусить
вивчити кожне число окремо. Словами нові коди складаються з уже знайомих слів.
Зворотне перетворення збирає групу за граматикою (сотні → десятки/11–19/одиниці,
десятки → одиниці; «нуль» завжди окремо) і не чіпає інших слів.
"""
import re

_UNITS = ["нуль", "один", "два", "три", "чотири", "п'ять", "шість", "сім", "вісім", "дев'ять"]
_TEENS = ["десять", "одинадцять", "дванадцять", "тринадцять", "чотирнадцять", "п'ятнадцять",
          "шістнадцять", "сімнадцять", "вісімнадцять", "дев'ятнадцять"]
_TENS = {2: "двадцять", 3: "тридцять", 4: "сорок", 5: "п'ятдесят", 6: "шістдесят", 7: "сімдесят",
         8: "вісімдесят", 9: "дев'яносто"}
_HUNDREDS = {1: "сто", 2: "двісті", 3: "триста", 4: "чотириста", 5: "п'ятсот", 6: "шістсот",
             7: "сімсот", 8: "вісімсот", 9: "дев'ятсот"}

_APOSTROPHES = re.compile(r"[’'ʼ`]")
_KEY = lambda word: _APOSTROPHES.sub("", word.casefold())
# рівень: 1 сотні, 2 десятки, 3 — 10–19, 4 — одиниці, 0 — нуль (завжди окрема група)
_LEVEL = {}
for value, word in enumerate(_UNITS):
    _LEVEL[_KEY(word)] = (0 if value == 0 else 4, value)
_LEVEL["одна"] = _LEVEL["одне"] = (4, 1)
_LEVEL["дві"] = (4, 2)
for value, word in enumerate(_TEENS, 10):
    _LEVEL[_KEY(word)] = (3, value)
for tens, word in _TENS.items():
    _LEVEL[_KEY(word)] = (2, tens * 10)
for hundreds, word in _HUNDREDS.items():
    _LEVEL[_KEY(word)] = (1, hundreds * 100)
_FOLLOWS = {1: (2, 3, 4), 2: (4,)}
_DIGITS = re.compile(r"\d+")
_WORD = re.compile(r"[\w’'ʼ`]+")


def number_to_words(group):
    """'0' → 'нуль', '069' → 'нуль шістдесят дев'ять', '956' → 'дев'ятсот п'ятдесят шість'."""
    if group.startswith("0") and len(group) > 1:
        return " ".join(["нуль", number_to_words(group[1:])])
    value = int(group)
    if value >= 1000:
        return " ".join(_UNITS[int(d)] for d in group)
    words = []
    if value >= 100:
        words.append(_HUNDREDS[value // 100])
        value %= 100
        if not value:
            return words[0]
    if value >= 20:
        words.append(_TENS[value // 10])
        if value % 10:
            words.append(_UNITS[value % 10])
    elif value >= 10:
        words.append(_TEENS[value - 10])
    elif value or not words:
        words.append(_UNITS[value])
    return " ".join(words)


def digits_to_words(text):
    """Кожна група цифр у тексті → слова; решта тексту без змін."""
    return _DIGITS.sub(lambda m: number_to_words(m.group()), text)


def words_to_digits(text):
    """Числівники → групи цифр за граматикою; розділові знаки, регістр і інші слова без змін."""
    out, pos = [], 0
    group = None          # [start, end, value, level]
    for match in _WORD.finditer(text):
        entry = _LEVEL.get(_KEY(match.group()))
        between = text[group[1]:match.start()] if group else ""
        if entry and group and not between.strip() and entry[0] in _FOLLOWS.get(group[3], ()):
            group[1], group[2], group[3] = match.end(), group[2] + entry[1], entry[0]
            continue
        if group:
            out.append(text[pos:group[0]] + str(group[2]))
            pos, group = group[1], None
        if entry:
            group = [match.start(), match.end(), entry[1], entry[0]]
    if group:
        out.append(text[pos:group[0]] + str(group[2]))
        pos = group[1]
    out.append(text[pos:])
    return "".join(out)
