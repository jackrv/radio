"""Запит вибірки — лише читання, без створення відсутньої БД."""
from pathlib import Path
from shared.mention_selection import find


def read(root, query, db_path=None):
    """Фрази — з панелі (SELECTION_TERMS); без бази панелі — з запиту (тести, старий шлях)."""
    if db_path:
        from shared.runtime_settings import stored_value
        terms = stored_value(db_path, 'SELECTION_TERMS')
        if not terms.strip():
            raise ValueError('Фрази вибірки не задано: панель Pi → «Сигнали рації»')
    else:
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
    result = find(root, terms, since, until, order='new', offset=offset, limit=limit, signals=True)
    return {key: value for key, value in result.items() if key != 'ids'}
