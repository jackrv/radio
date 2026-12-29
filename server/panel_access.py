"""Посилання на панель із ключем для адміністратора бота (/panel).

Сам ключ доступу не дає: панель слухає лише адресу Tailscale й пускає тільки пристрої її власника.
Ключ тут лише читається; створює його панель (server/api/local_dashboard.py).
"""
from urllib.parse import urlsplit

import config
from shared import telegram_common
from shared.paths import place

PORT = 8766


def panel_link(base=None):
    """http://<ім'я>.<мережа>.ts.net:8766/#ключ або None (панель ще не запускалась чи немає Tailscale)."""
    path = place(base or config.BASE_DIR, ".radio345-local-admin") / "key"
    try:
        if path.is_symlink():
            return None
        key = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    host = urlsplit(telegram_common.public_api_url() or "").hostname
    return f"http://{host}:{PORT}/#{key}" if host and len(key) >= 32 else None
