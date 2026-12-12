import math
import re

from shared.callsigns import FOLD, basic_normalize, normalize, to_items, dictionary_address_forms


def fmt(items):
    """Форматирует найденные позывные и команды."""
    return ", ".join(
        f"{name} {number}" if number else name
        for name, number, _ in items
    )


def spoken_number(number):
    """Чотирицифровий код вимовляють парами: 4242 -> «42 42»; код із нулем попереду — 022 -> «0 22»."""
    if len(number) == 4 and number.isdigit():
        return f"{number[:2]} {number[2:]}"
    if len(number) == 3 and number.isdigit() and number.startswith("0"):
        return f"0 {number[1:]}"
    return number


def fmt_spoken(items, partial=()):
    """Знайдені команди так, як їх вимовляють: «злива 42 42, грім».

    ``partial`` — (назва, номер) команд, чий код почуто наполовину: «злива 42 42 (почуто «42»)».
    """
    def one(name, number):
        if not number:
            return name
        text = f"{name} {spoken_number(number)}"
        heard = "0" if number.startswith("0") and len(number) != 4 else number[:2]
        return f"{text} (почуто «{heard}»)" if (name, number) in partial else text
    return ", ".join(one(name, number) for name, number, _ in items)


_WORD = re.compile(r"[^\W\d_]+(?:[’'ʼ`][^\W\d_]+)*")
_NUMBER_TAIL = re.compile(r"[\s,.;:–—-]*\d[\d\s,.;:–—-]*")


def canonical_text(text, dictionaries):
    """Слово, впізнане разом із точним номером словника, пишеться як у словнику.

    «злата 42 42» -> «злива 42 42» лише тоді, коли саме це слово з саме цим
    номером дало збіг. Номери, решта тексту й незрозумілі шматки не змінюються.
    Слово, яке саме є назвою словника, лишається: його тлумачення видно в шапці.
    """
    known = {name for dictionary in dictionaries for name in dictionary.names}
    address_forms = dictionary_address_forms(known)
    out, last = [], 0
    for word in _WORD.finditer(text):
        tail = _NUMBER_TAIL.match(text, word.end())
        if not tail:
            continue
        heard = basic_normalize(word.group())
        if heard in address_forms:
            continue
        snippet = text[word.start():tail.end()]
        hit = None
        for dictionary in dictionaries:
            hit = next((m for m in dictionary.matches(snippet) if m.exact), None)
            if hit:
                break
        if not hit or hit.heard != heard or heard in known:
            continue
        name = hit.name[:1].upper() + hit.name[1:] if word.group()[:1].isupper() else hit.name
        out += [text[last:word.start()], name]
        last = word.end()
    return "".join(out) + text[last:]


GARBAGE_DEFAULTS = {
    "min_words": 12,
    "min_unique_ratio": 0.25,
    "max_words_per_s": 5.0,
    "extra_words": 3,
}


def looks_like_garbage(text: str, duration_s: float, *, min_words=12, min_unique_ratio=0.25,
                       max_words_per_s=5.0, extra_words=3) -> bool:
    """Отсекает длинные фрагменты с признаками мусорного распознавания.

    Пороги редагуються в локальній панелі (runtime_settings) без перезапуску.
    """
    tokens = normalize(text).split()

    if len(tokens) < min_words:
        return False

    if len(set(tokens)) / len(tokens) < min_unique_ratio:
        return True

    return len(tokens) > duration_s * max_words_per_s + extra_words


def is_short_garbage(text: str, short_garbage: set[str]) -> bool:
    """Проверяет известные короткие ложные распознавания."""
    return normalize(text) in short_garbage


def is_low_confidence_short(text: str, segments, callsigns, commands, *, max_words=2, logprob=-0.7) -> bool:
    """Короткий текст, у якому Whisper не впевнений: найчастіше вигадка на шумі.

    ``segments`` — сегменти Whisper з ``avg_logprob``; береться найнижчий. Без
    оцінок правило не діє. Команда (будь-яка) чи позивний із номером захищають
    фразу: «Дуб 42» з низькою впевненістю важливіше за пропущене сміття.
    """
    words = re.findall(r"[^\W_]+", text or "")
    if not words or len(words) > max_words:
        return False
    scores = [s.get("avg_logprob") for s in segments or () if isinstance(s, dict)]
    scores = [s for s in scores if isinstance(s, (int, float)) and math.isfinite(s)]
    if not scores or min(scores) >= logprob:
        return False
    if commands.find(text) or any(num for _name, num, _score in callsigns.find(text)):
        return False
    return True


def is_bare_callsign(text: str, cs_found, callsigns) -> bool:
    """Лише позивні без номера й нічого більше: «Дуб», «дуб, дуб».

    Позивний без номера в ефірі завжди йде з командою або текстом, тож саме слово —
    це найчастіше вигадка Whisper (ім’я з підказки на звуку без мовлення).
    """
    if not cs_found or any(item[1] for item in cs_found):
        return False
    words = normalize(text).split()
    return bool(words) and all(
        not word.isdigit() and any(item[1] is None for item in callsigns.find(word)) for word in words)


_SELF = re.compile(r"(?<![\w’'ʼ`])я(?![\w’'ʼ`])", re.IGNORECASE)


def confident_roles(text, to_found, from_found, callsigns):
    """Ролі з тексту Whisper без сумнівних позивних без номера.

    Позивний без номера Whisper часто бере з підказки. У «кому/від» він лишається, лише
    якщо стоїть у впевненій позиції: на початку фрази (в «шапці» з позивних і цифр),
    одразу після «я» або у фразі до 3 слів. Знахідки позивних і доставка не змінюються.
    22.11.2026, docs/reports/2026-11-22-callsign-leak.md: holdout хибних у ролях 102 → 70,
    вірних 135 → 134.
    """
    if not any(not item[1] for item in (*to_found, *from_found)):
        return to_found, from_found
    words = [w.translate(FOLD) for w in normalize(text).split()]
    try:
        names = {n.translate(FOLD) for n in getattr(callsigns, "names", ())}
    except TypeError:
        names = set()

    def confident(name):
        if len(words) <= 3:
            return True
        target = name.translate(FOLD)
        for i, word in enumerate(words):
            if word != target:
                continue
            if i > 0 and words[i - 1] == "я":
                return True
            if all(w in names or w.isdigit() for w in words[:i]):
                return True
        return False

    keep = lambda found: [item for item in found if item[1] or confident(item[0])]
    return keep(to_found), keep(from_found)


def split_roles(text: str, callsigns):
    """Адресати й відправник за шаблонами ролей (shared/role_patterns.py, список у панелі)."""
    from shared.role_patterns import match_roles
    to_found, from_found, _ = match_roles(text, callsigns)
    return to_found, from_found


def correction_is_safe(
    original: str,
    corrected: str,
    dictionaries: tuple,
) -> bool:
    """Не принимает исправление LLM, если оно теряет важные данные."""
    if not corrected or not corrected.strip():
        return False

    original_items = to_items(original)
    corrected_items = to_items(corrected)

    original_numbers = [
        value for kind, value in original_items if kind == "num"
    ]
    corrected_numbers = [
        value for kind, value in corrected_items if kind == "num"
    ]

    if original_numbers != corrected_numbers:
        return False

    original_words = [
        value for kind, value in original_items if kind == "word"
    ]
    corrected_words = [
        value for kind, value in corrected_items if kind == "word"
    ]

    if len(corrected_words) != len(original_words):
        return False


    # Защищаем уже правильно написанные словарные названия.
    for dictionary in dictionaries:
        for name in getattr(dictionary, "names", ()):
            canonical = to_items(name)
            if not canonical:
                continue

            size = len(canonical)

            present_before = any(
                original_items[j:j + size] == canonical
                for j in range(len(original_items) - size + 1)
            )

            present_after = any(
                corrected_items[j:j + size] == canonical
                for j in range(len(corrected_items) - size + 1)
            )

            if present_before and not present_after:
                return False

    for dictionary in dictionaries:
        before = {
            (name, number): score
            for name, number, score in dictionary.find(original)
        }
        after = {
            (name, number): score
            for name, number, score in dictionary.find(corrected)
        }

        # Проверяем словарные названия независимо от номеров.
        # find() может не обнаружить название с неверным номером.
        from shared.callsigns import FOLD

        original_folded = [
            value.translate(FOLD)
            for kind, value in original_items
            if kind == "word"
        ]
        corrected_folded = [
            value.translate(FOLD)
            for kind, value in corrected_items
            if kind == "word"
        ]

        for name in getattr(dictionary, "names", ()):
            canonical = [
                value.translate(FOLD)
                for kind, value in to_items(name)
                if kind == "word"
            ]

            if not canonical:
                continue

            size = len(canonical)

            present_before = any(
                original_folded[j:j + size] == canonical
                for j in range(len(original_folded) - size + 1)
            )

            present_after = any(
                corrected_folded[j:j + size] == canonical
                for j in range(len(corrected_folded) - size + 1)
            )

            # Разрешаем исправление ранее найденного позывного,
            # например его известного алиаса.
            recognized_before = any(
                found_name == name
                for found_name, number in before
            )

            if (
                present_after
                and not present_before
                and not recognized_before
            ):
                return False

        # LLM не должна создавать новые команды или позывные.
        for key in after:
            if key not in before:
                return False

        for key, old_score in before.items():
            if key not in after or after[key] < old_score:
                return False

    return True
