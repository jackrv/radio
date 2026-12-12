"""Шаблони ролей: хто в передачі «кому», а хто «від» (список «Шаблони ролей» у панелі).

Шаблон описує всю передачу; перший шаблон згори, що підійшов, і дає ролі.
Якщо не підійшов жоден — усі позивні вважаються адресатами, відправника немає.

Місця:

- ``{Кому}`` — позивний-адресат (той самий позивний підряд кілька разів — теж одне місце);
- ``{Від}`` — позивний-відправник; ``{Від№}`` — лише з номером зі словника;
- ``{Ч}`` — одна чи кілька груп цифр, що не є номером позивного;
- ``…`` — будь-які слова й числа; позивні — лише ті, що вже стоять на місцях шаблону
  («Клен 15, 30 92, прийом / Клен 15, прийнято»);
- ``*`` — будь-що; позивні тут без ролі (зазвичай наступна передача, злита з цією);
- ``{Кому…}`` — будь-що; усі позивні тут — адресати;
- слова пишуться як є («посилку не отримав»), регістр, апостроф і розділові знаки не важливі.

«…», «*» і «{Кому…}» доходять лише до першого наступного слова шаблону:
у «{Кому…} я {Від} *» важить перше «я» у фразі.

Той самий позивний не може бути водночас «кому» й «від» — тоді шаблон не підходить.
Шаблони лише розставляють ролі: текст і знайдені позивні вони не змінюють.
"""

import re
from typing import NamedTuple

from shared import default_text_lists
from shared.callsigns import FOLD, basic_normalize, to_items

SLOTS = {"кому": ("TO",), "від": ("FROM", False), "від№": ("FROM", True), "ч": ("NUMS",), "кому…": ("TO_ANY",)}
WILDCARDS = ("ANY", "ALL", "TO_ANY")
_ELEMENT = re.compile(r"\{([^}]*)\}|…|\.\.\.|\*|[^\W\d_]+(?:[’'ʼ`-][^\W\d_]+)*|\d+")


class _Token(NamedTuple):
    kind: str            # "CS" — позивний, "N" — число, "W" — слово
    value: object        # Match для позивного, інакше текст


def _fold(word):
    return basic_normalize(word).translate(FOLD)


def parse_role_pattern(line):
    """«{Від}, посилку не отримав, …» → елементи; ValueError з поясненням."""
    elements = []
    for match in _ELEMENT.finditer(line):
        if match.group(1) is not None:
            name = match.group(1).strip().lower().replace("...", "…").replace(" ", "")
            slot = SLOTS.get(name)
            if slot is not None and slot[0] == "TO_ANY" and elements and elements[-1][0] in WILDCARDS:
                raise ValueError("два «…» чи «*» поспіль")
            if slot is None:
                raise ValueError(f"невідоме місце «{{{match.group(1)}}}»: є {{Кому}}, {{Від}}, {{Від№}}, {{Ч}}, {{Кому…}}")
            elements.append(slot)
        elif match.group() in ("…", "...", "*"):
            if elements and elements[-1][0] in WILDCARDS:
                raise ValueError("два «…» чи «*» поспіль")
            elements.append(("ALL",) if match.group() == "*" else ("ANY",))
        elif match.group().isdigit():
            raise ValueError("числа в шаблоні — лише місцем {Ч}")
        else:
            elements.append(("W", _fold(match.group())))
    if not any(e[0] in ("TO", "FROM", "TO_ANY") for e in elements):
        raise ValueError("потрібне місце {Кому}, {Від} чи {Кому…}")
    return tuple(elements)


def _parse_all(lines):
    parsed = []
    for line in lines:
        try:
            parsed.append((line, parse_role_pattern(line)))
        except ValueError:
            continue
    return tuple(parsed)


# До першого читання бази (тести, лабораторія, бот без бази) — початкові шаблони.
PATTERNS = _parse_all(default_text_lists.enabled("role_patterns"))


def configure_roles(lines):
    """Застосувати шаблони ролей зі SQLite; непридатні рядки пропускаються (їх не збереже панель)."""
    global PATTERNS
    PATTERNS = _parse_all(lines)


def _stream(text, callsigns):
    items = to_items(text)
    starts = {m.start: m for m in callsigns.matches(text) if m.start >= 0}
    tokens, i = [], 0
    while i < len(items):
        match = starts.get(i)
        if match is not None:
            tokens.append(_Token("CS", match))
            i = max(match.end, i + 1)
            continue
        kind, value = items[i]
        tokens.append(_Token("N" if kind == "num" else "W", value if kind == "num" else _fold(value)))
        i += 1
    return tokens


def _key(match):
    return match.name, match.number


def _valid(roles):
    """Той самий позивний не буває і «кому», і «від»; у «…» — лише позивні з місць шаблону."""
    to = {_key(m) for role, m in roles if role == "to"}
    sender = {_key(m) for role, m in roles if role == "from"}
    return not to & sender and all(_key(m) in to | sender for role, m in roles if role == "seen")


def _match(elements, tokens):
    """[(роль, Match)] для всього тексту або None; перебір з поверненням, найкоротші варіанти першими."""
    n, m = len(elements), len(tokens)

    def go(i, j, acc):
        if i == n:
            return acc if j == m and _valid(acc) else None
        kind = elements[i][0]
        if kind in WILDCARDS:
            word = elements[i + 1][1] if i + 1 < n and elements[i + 1][0] == "W" else None
            role = {"TO_ANY": "to", "ANY": "seen"}.get(kind)
            for k in range(j, m + 1):
                at_word = word is not None and k < m and tokens[k] == ("W", word)
                if word is None or at_word:
                    own = [(role, t.value) for t in tokens[j:k] if t.kind == "CS"] if role else []
                    found = go(i + 1, k, acc + own)
                    if found is not None or at_word:
                        return found              # лише до першого такого слова
            return None
        if j >= m:
            return None
        token = tokens[j]
        if kind == "W":
            return go(i + 1, j + 1, acc) if token.kind == "W" and token.value == elements[i][1] else None
        if kind == "NUMS":
            k = j
            while k < m and tokens[k].kind == "N":
                k += 1
                found = go(i + 1, k, acc)
                if found is not None:
                    return found
            return None
        if token.kind != "CS" or (kind == "FROM" and elements[i][1] and not token.value.number):
            return None
        # Той самий позивний підряд («Береза 56, береза 56») — одне місце.
        own = acc + [("to" if kind == "TO" else "from", token.value)]
        k = j + 1
        while True:
            found = go(i + 1, k, own)
            if found is not None:
                return found
            if k < m and tokens[k].kind == "CS" and _key(tokens[k].value) == _key(token.value):
                k += 1
            else:
                return None

    return go(0, 0, [])


def _unique(matches):
    seen, out = set(), []
    for match in matches:
        if _key(match) not in seen:
            seen.add(_key(match))
            out.append((match.name, match.number, match.score))
    return out


def match_roles(text, callsigns, patterns=None):
    """(кому, від, шаблон або None): як ``Callsigns.find`` — [(назва, номер, схожість)]."""
    patterns = PATTERNS if patterns is None else patterns
    tokens = _stream(text, callsigns)
    if tokens:
        for line, elements in patterns:
            roles = _match(elements, tokens)
            if roles is None:
                continue
            return _unique(m for role, m in roles if role == "to"), _unique(m for role, m in roles if role == "from"), line
    return callsigns.find(text), [], None


def evaluate(rows, callsigns, before, after, *, show=15):
    """Шаблони ролей на розмічених вами записах: скільки «кому»/«від» збігається з розміткою.

    ``rows`` — (id, еталон, кому, від) однієї передачі; ``before``/``after`` — рядки шаблонів.
    Нічого не зберігає.
    """
    from shared.analyzer import fmt
    from shared.text_metrics import metric_words
    same = lambda found, label: metric_words(fmt(found)) == metric_words(label or "")
    variants = {"before": _parse_all(before), "after": _parse_all(after)}
    totals = {key: {"recipient": 0, "sender": 0} for key in variants}
    examples, better, worse = [], 0, 0
    for record_id, reference, recipient, sender in rows:
        result = {}
        for key, patterns in variants.items():
            to, by, line = match_roles(reference, callsigns, patterns)
            hits = same(to, recipient) + same(by, sender)
            totals[key]["recipient"] += same(to, recipient)
            totals[key]["sender"] += same(by, sender)
            result[key] = (hits, f"кому: {fmt(to) or '—'} · від: {fmt(by) or '—'}", line)
        if result["before"][1] != result["after"][1]:
            delta = result["before"][0] - result["after"][0]   # >0 — гірше, як у перевірці тексту
            better += delta < 0
            worse += delta > 0
            examples.append({"id": record_id, "reference": reference, "delta": delta,
                             "before": result["before"][1], "after": result["after"][1],
                             "labelled": f"кому: {recipient or '—'} · від: {sender or '—'}",
                             "matched_patterns": [result["after"][2]] if result["after"][2] else []})
    examples.sort(key=lambda e: -e["delta"])
    return {"roles": True, "records": len(rows), "changed": len(examples), "better": better, "worse": worse,
            "before": totals["before"], "after": totals["after"], "examples": examples[:show]}
