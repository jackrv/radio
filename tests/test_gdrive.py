"""Копії бази на Google Drive: вхід за кодом, вивантаження частинами з лімітом копій, перенесення в майстрі.

Google тут — підробка в пам'яті: мережі тести не торкаються.
"""
import json
import sqlite3
from contextlib import closing

import pytest

from shared import gdrive as g
from tests.test_db_import import make
from tests.test_miniapp_management import setup  # noqa: F401  (фікстура тимчасової бази)

CLIENT = "123-abc.apps.googleusercontent.com"


class Response:
    def __init__(self, status=200, body=None, headers=None, content=b""):
        self.status_code, self._body, self.headers, self.content = status, body or {}, headers or {}, content

    def json(self):
        return self._body

    def iter_content(self, size):
        yield self.content


class FakeGoogle:
    """Мінімум OAuth і Drive v3: те, що викликає shared.gdrive."""

    def __init__(self):
        self.files, self.calls, self.token_replies, self.next_id = {}, [], [], 0

    def _id(self):
        self.next_id += 1
        return f"f{self.next_id}"

    def post(self, url, data=None, json=None, params=None, headers=None, timeout=None):
        self.calls.append(("post", url))
        if url == g.DEVICE_URL:
            return Response(body={"device_code": "dev", "user_code": "ABCD-EFGH",
                                  "verification_url": "https://www.google.com/device", "interval": 5, "expires_in": 1800})
        if url == g.TOKEN_URL:
            if data.get("grant_type") == "refresh_token":
                return Response(body={"access_token": "acc"})
            return self.token_replies.pop(0)
        if url == g.REVOKE_URL:
            return Response()
        if url == g.FILES:   # тека
            fid = self._id()
            self.files[fid] = {"id": fid, **json, "parents": []}
            return Response(body={"id": fid})
        if url == g.UPLOAD:
            self.upload = {"meta": json, "data": b"", "size": int(headers["X-Upload-Content-Length"])}
            return Response(headers={"Location": "https://upload.example/session"})
        raise AssertionError(url)

    def put(self, url, data=None, headers=None, timeout=None):
        self.upload["data"] += data
        if len(self.upload["data"]) < self.upload["size"]:
            return Response(308)
        fid = self._id()
        self.files[fid] = {"id": fid, "name": self.upload["meta"]["name"], "parents": self.upload["meta"]["parents"],
                           "size": str(len(self.upload["data"])), "createdTime": f"2026-12-{fid[1:].zfill(2)}T00:00:00Z",
                           "data": self.upload["data"]}
        return Response(200, {"id": fid})

    def get(self, url, params=None, headers=None, timeout=None, stream=False):
        q = (params or {}).get("q", "")
        if url == g.FILES and "mimeType" in q:
            return Response(body={"files": [{"id": f["id"]} for f in self.files.values() if f.get("mimeType") == g.FOLDER_MIME]})
        if url == g.FILES:
            parent = q.split("'")[1]
            found = sorted((f for f in self.files.values() if parent in f.get("parents", [])),
                           key=lambda f: f["createdTime"], reverse=True)
            return Response(body={"files": [{k: f[k] for k in ("id", "name", "size", "createdTime")} for f in found]})
        fid = url.rsplit("/", 1)[1]
        if fid not in self.files:
            return Response(404)
        if (params or {}).get("alt") == "media":
            return Response(content=self.files[fid]["data"])
        return Response(body={"id": fid, "trashed": False})

    def delete(self, url, headers=None, timeout=None):
        self.files.pop(url.rsplit("/", 1)[1], None)
        return Response(204)


def connected(db, google):
    g.save_client(db, CLIENT, "secret-value-1")
    g.begin_login(db, google)
    google.token_replies = [Response(428, {"error": "authorization_pending"}), Response(body={"refresh_token": "ref"})]
    assert g.poll_login(db, google, clock=lambda: 1e12)["connected"] is False
    assert g.poll_login(db, google, clock=lambda: 2e12)["connected"] is True


def test_client_is_checked_and_secret_never_shown(tmp_path):
    db = tmp_path / "events.db"
    with pytest.raises(g.DriveError, match="googleusercontent"):
        g.save_client(db, "not-a-client", "secret-value-1")
    g.save_client(db, CLIENT, "secret-value-1")
    assert "secret-value-1" not in json.dumps(g.status(db))


def test_device_login_shows_code_then_connects(tmp_path):
    db, google = tmp_path / "events.db", FakeGoogle()
    g.save_client(db, CLIENT, "secret-value-1")
    started = g.begin_login(db, google)
    assert started["code"] == {"user_code": "ABCD-EFGH", "url": "https://www.google.com/device"}
    google.token_replies = [Response(428, {"error": "authorization_pending"}), Response(body={"refresh_token": "ref"})]
    assert g.poll_login(db, google, clock=lambda: 1e12)["code"]
    assert g.poll_login(db, google, clock=lambda: 1e12 + 1)["code"], "не частіше за interval"
    done = g.poll_login(db, google, clock=lambda: 2e12)
    assert done["connected"] and not done["code"]
    g.begin_login(db, google)
    google.token_replies = [Response(400, {"error": "access_denied"})]
    with pytest.raises(g.DriveError, match="скасовано"):
        g.poll_login(db, google, clock=lambda: 3e12)


def test_upload_in_chunks_keeps_last_copies_and_reads_back(tmp_path, monkeypatch):
    db, google = tmp_path / "events.db", FakeGoogle()
    connected(db, google)
    monkeypatch.setattr(g, "CHUNK", 256 * 1024)
    paths = []
    for day in range(3):
        path = tmp_path / f"events-auto-2026120{day}T000000Z.db"
        path.write_bytes(bytes([day]) * (600 * 1024))
        paths.append(path)
        g.Drive(db, google).upload(path, keep=2)
    listed = g.Drive(db, google).backups()
    assert [f["name"] for f in listed] == [paths[2].name, paths[1].name], "старіші за ліміт прибрано"
    target = tmp_path / "back.db"
    assert g.Drive(db, google).download(listed[0]["id"], target, limit=10 ** 7) == 600 * 1024
    assert target.read_bytes() == paths[2].read_bytes()
    with pytest.raises(g.DriveError):
        g.Drive(db, google).download("../x", target, limit=10)
    assert len([f for f in google.files.values() if f.get("mimeType") == g.FOLDER_MIME]) == 1, "тека одна"


def test_quiet_upload_records_error_and_skips_when_not_connected(tmp_path):
    db, google = tmp_path / "events.db", FakeGoogle()
    path = tmp_path / "events-auto-20261201T000000Z.db"
    path.write_bytes(b"x")
    assert g.upload_quietly(db, path, http=google) is None and not google.calls
    connected(db, google)
    google.put = lambda *a, **k: Response(500)
    assert g.upload_quietly(db, path, http=google) is None
    assert "500" in g.status(db)["last_error"]["text"]


def test_wizard_imports_backup_from_drive_and_panel_serves_local_copy(setup, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server.api.panel.setup as panel_setup
    import shared.user_store as ds
    from server.api.local_dashboard import create_dashboard
    monkeypatch.setattr(panel_setup, "systemd_units", lambda: (lambda names: [], lambda names: None))
    _, path = setup
    source = tmp_path / "old.db"
    make(source, entries=6)
    google = FakeGoogle()
    monkeypatch.setattr(g, "requests", type("R", (), {"post": google.post, "get": google.get, "put": google.put,
                                                     "delete": google.delete, "RequestException": OSError}))
    connected(path, google)
    g.Drive(path, google).upload(source)
    file_id = g.Drive(path, google).backups()[0]["id"]
    backups = tmp_path / "b"
    backups.mkdir()
    (backups / "events-auto-20261201T000000Z.db").write_bytes(b"copy")
    origin, key = "http://127.0.0.1:8766", "x" * 43
    app = create_dashboard(path, key, diagnostics_path=tmp_path / "d.json", recordings_dir=tmp_path / "r", backup_dir=backups)
    with TestClient(app, base_url=origin, client=("127.0.0.1", 12345)) as client:
        headers = {"Origin": origin}
        assert client.post("/session", json={"token": key}, headers=headers).status_code == 204
        assert client.get("/api/backups/events-auto-20261201T000000Z.db/download").content == b"copy"
        assert client.get("/api/backups/..%2Fevents.db/download").status_code == 404
        assert client.get("/api/gdrive").json()["connected"]
        assert client.post(f"/api/setup/database/drive/{file_id}", headers=headers).status_code == 409, "є адміністратор"
        monkeypatch.setattr(ds, "has_active_admin", lambda p: False)
        done = client.post(f"/api/setup/database/drive/{file_id}", headers=headers)
    assert done.status_code == 200 and done.json()["counts"]["entries"] == 6
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(*) FROM dictionary_entries").fetchone()[0] == 6


@pytest.mark.parametrize("content", [{"id": CLIENT, "secret": "secret-value-1"},
                                     {"installed": {"client_id": CLIENT, "client_secret": "secret-value-1"}}])
def test_client_file_leaves_only_the_login_button(tmp_path, content):
    db, google = tmp_path / "events.db", FakeGoogle()
    assert g.status(db)["client"] is False
    path = g.place(g.root_of(db), g.CLIENT_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("не JSON", encoding="utf-8")
    assert g.status(db)["client"] is False
    path.write_text(json.dumps(content), encoding="utf-8")
    assert g.status(db)["client"] is True and "secret-value-1" not in json.dumps(g.status(db))
    assert g.begin_login(db, google)["code"]
    path.unlink()
    assert g.status(db)["client"] is True, "клієнт переїжджає разом із базою"
