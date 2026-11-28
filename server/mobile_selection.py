"""Readonly вибірка архіву для власних телефонів Tailscale."""
from pathlib import Path
from shared.mention_selection import find


def reader(root):
    def selection(query):
        terms = query.get('terms', [''])[0]
        if len(terms) > 3030:
            raise ValueError('Забагато фраз')
        try:
            since = float(query.get('since', [''])[0])
            until = float(query.get('until', [''])[0])
            offset = int(query.get('offset', ['0'])[0])
            limit = int(query.get('limit', ['50'])[0])
        except (ValueError, TypeError):
            raise ValueError('Перевірте період і сторінку вибірки') from None
        if not (Path(root) / 'index.sqlite3').is_file():
            raise FileNotFoundError('Архів поки недоступний')
        result = find(root, terms, since, until, order='new', offset=offset, limit=limit)
        return {key: value for key, value in result.items() if key != 'ids'}
    return selection
