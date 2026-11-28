"""Запит вибірки — лише читання, без створення відсутньої БД."""
from pathlib import Path
from shared.mention_selection import find


def read(root, query):
    terms = query.get('terms', [''])[0]
    if len(terms) > 3030:
        raise ValueError('Забагато фраз')
    try:
        since, until = float(query.get('since', [''])[0]), float(query.get('until', [''])[0])
        offset, limit = int(query.get('offset', ['0'])[0]), int(query.get('limit', ['50'])[0])
    except (ValueError, TypeError):
        raise ValueError('Перевірте період і сторінку вибірки') from None
    if not (Path(root) / 'index.sqlite3').is_file():
        raise FileNotFoundError('Архів поки недоступний')
    result = find(root, terms, since, until, order='new', offset=offset, limit=limit)
    return {key: value for key, value in result.items() if key != 'ids'}
