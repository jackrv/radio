import sqlite3
from contextlib import closing

import pytest

from shared import db_import as d
from tests.test_miniapp_management import setup  # noqa: F401  (фікстура тимчасової бази)


def make(path, entries=2, admin=False):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE dictionary_entries (id INTEGER PRIMARY KEY, raw_line TEXT)")
        db.execute("CREATE TABLE telegram_users (user_id INTEGER PRIMARY KEY, role TEXT, enabled INTEGER)")
        db.executemany("INSERT INTO dictionary_entries (raw_line) VALUES (?)", [(f"Тест{i}: 1",) for i in range(entries)])
        if admin:
            db.execute("INSERT INTO telegram_users VALUES (1001, 'admin', 1)")
        db.commit()


def test_inspect_rejects_non_sqlite_and_foreign_db(tmp_path):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"not a database at all" * 100)
    with pytest.raises(d.ImportRefused, match="SQLite"):
        d.inspect(junk)
    other = tmp_path / "other.db"
    with closing(sqlite3.connect(other)) as db:
        db.execute("CREATE TABLE something (x)")
    with pytest.raises(d.ImportRefused, match="dictionary_entries"):
        d.inspect(other)
    good = tmp_path / "good.db"
    make(good, entries=3, admin=True)
    assert d.inspect(good) == {"entries": 3, "events": 0, "users": 1, "admins": 1}


def test_import_backs_up_stops_copies_and_restarts(tmp_path):
    live, source = tmp_path / "events.db", tmp_path / "old.db"
    make(live, entries=0)
    make(source, entries=5, admin=True)
    calls = []
    result = d.import_database(source, live, tmp_path / "backups", has_admin=lambda p: False,
                               stop_units=lambda names: calls.append(("stop", names)) or ["node"],
                               start_units=lambda names: calls.append(("start", names)),
                               backup=lambda db, folder: calls.append(("backup", db)) or folder / "copy.db")
    assert [c[0] for c in calls] == ["backup", "stop", "start"] and calls[-1][1] == ["node"]
    assert result["counts"]["entries"] == 5
    with closing(sqlite3.connect(live)) as db:
        assert db.execute("SELECT COUNT(*) FROM dictionary_entries").fetchone()[0] == 5


def test_import_refused_when_admin_exists_and_restarts_after_failure(tmp_path):
    live, source = tmp_path / "events.db", tmp_path / "old.db"
    make(live)
    make(source)
    with pytest.raises(d.ImportRefused, match="адміністратор"):
        d.import_database(source, live, tmp_path, has_admin=lambda p: True,
                          stop_units=lambda n: pytest.fail("не зупиняти"), start_units=None, backup=None)
    started = []
    broken = tmp_path / "missing" / "events.db"   # копіювання впаде — служби все одно запускаються
    with pytest.raises(sqlite3.Error):
        d.import_database(source, broken, tmp_path, has_admin=lambda p: False, stop_units=lambda n: ["asr"],
                          start_units=started.append, backup=lambda *a: None)
    assert started == [["asr"]]


def test_endpoint_imports_only_without_admin(setup, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from server.api.local_dashboard import create_dashboard
    import server.api.panel.setup as panel_setup
    monkeypatch.setattr(panel_setup, "systemd_units", lambda: (lambda names: [], lambda names: None))
    origin, key = "http://127.0.0.1:8766", "x" * 43
    _, path = setup                       # фікстура з адміністратором
    source = tmp_path / "old.db"
    make(source, entries=4)
    app = create_dashboard(path, key, diagnostics_path=tmp_path / "d.json", recordings_dir=tmp_path / "r",
                           backup_dir=tmp_path / "b")
    with TestClient(app, base_url=origin, client=("127.0.0.1", 12345)) as client:
        assert client.post("/session", json={"token": key}, headers={"Origin": origin}).status_code == 204
        refused = client.post("/api/setup/database/import", content=source.read_bytes(), headers={"Origin": origin})
        assert refused.status_code == 409
        import server.dictionary_setup as ds
        monkeypatch.setattr(ds, "has_active_admin", lambda p: False)
        bad = client.post("/api/setup/database/import", content=b"junk" * 50, headers={"Origin": origin})
        assert bad.status_code == 422 and "SQLite" in bad.json()["detail"]
        done = client.post("/api/setup/database/import", content=source.read_bytes(), headers={"Origin": origin})
    assert done.status_code == 200 and done.json()["counts"]["entries"] == 4
    assert not [p for p in (tmp_path / "b").iterdir() if p.name.startswith("import-")]   # тимчасовий файл прибрано
