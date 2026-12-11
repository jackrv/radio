"""Перенесення старої бази events.db на свіжу Pi (майстер, крок «База»).

Лише поки немає активного адміністратора: робочу базу кнопкою не перезаписати. Порядок: перевірити
завантажений файл → копія поточної бази → зупинити служби, що пишуть у базу → скопіювати вміст
штатним sqlite3 backup (без підміни файлів під процесами й без чужого open/close WAL) → запустити
служби, що працювали. Архів записів (.local-recordings) не переноситься.
"""
import sqlite3
from contextlib import closing
from pathlib import Path

REQUIRED = ("dictionary_entries",)
UNITS = ("node", "asr", "bot", "api", "tunnel")   # пишуть у базу; панель — ні, вона й виконує перенесення


class ImportRefused(Exception):
    pass


def inspect(path) -> dict:
    """Перевірка завантаженого файла: SQLite, цілісність, потрібні таблиці. Повертає лічильники."""
    path = Path(path)
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ImportRefused("Файл бази пошкоджений (integrity_check)")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            missing = [t for t in REQUIRED if t not in tables]
            if missing:
                raise ImportRefused("Це не база Radio 345: немає таблиці " + ", ".join(missing))
            count = lambda t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] if t in tables else 0
            admins = db.execute("SELECT COUNT(*) FROM telegram_users WHERE role='admin' AND enabled=1").fetchone()[0] \
                if "telegram_users" in tables else 0
            return {"entries": count("dictionary_entries"), "events": count("radio_events"),
                    "users": count("telegram_users"), "admins": admins}
    except sqlite3.DatabaseError:
        raise ImportRefused("Це не файл SQLite") from None


def import_database(source, live_db, backup_dir, *, has_admin, stop_units, start_units, backup):
    """Повертає {"counts", "backup"}; ImportRefused — якщо не можна. Функції служб передає виклик."""
    if has_admin(live_db):
        raise ImportRefused("У поточній базі вже є адміністратор: перенесення лише для свіжої Pi")
    counts = inspect(source)
    saved = backup(live_db, backup_dir) if Path(live_db).is_file() else None
    stopped = stop_units(UNITS)
    try:
        with closing(sqlite3.connect(f"{Path(source).resolve().as_uri()}?mode=ro", uri=True)) as src, \
                closing(sqlite3.connect(live_db, timeout=30)) as dst:
            src.backup(dst)
    finally:
        start_units(stopped)
    return {"counts": counts, "backup": str(saved) if saved else None}
