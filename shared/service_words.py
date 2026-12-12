"""Службові слова ефіру («прийом», «я», «на», «чую»…) — один список у панелі («Тексти»).

Їх майже завжди почуто правильно й вони не є позивними, тож:
- шаблони фраз і звороти не переписують їх на інше слово (phrase_patterns, template_text);
- навчена заміна, що зачіпає службове слово, не стає правилом (word_rule_validation);
- у тексті вони пишуться з малої літери (transcript_format);
- почуте службове слово не пропонується як варіант позивного (alias_candidates).

Рядок у панелі — кілька слів через кому. Зберігаються як basic_normalize (без апострофа й регістру).
"""
import re

from shared import default_text_lists
from shared.callsigns import basic_normalize

_SPLIT = re.compile(r"[,;\s]+")


def words_of(lines):
    """Рядки «прийом, прийнято, …» → слова в порядку появи, без повторів."""
    return tuple(dict.fromkeys(w for line in lines for w in (basic_normalize(p) for p in _SPLIT.split(line)) if w))


WORDS = frozenset(words_of(default_text_lists.enabled("service_words")))


def configure_service_words(words):
    """Застосувати список зі SQLite (живе оновлення, без перезапуску)."""
    global WORDS
    WORDS = frozenset(words_of(words))


def is_service(word):
    return basic_normalize(word) in WORDS
