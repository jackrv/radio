from fastapi.testclient import TestClient

from server import setup_mode as m

RUNNING = {"BackendState": "Running", "Self": {"DNSName": "test-pi.example.ts.net."}}


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_needed_only_without_tailscale_and_admin():
    assert m.needed({"BackendState": "NeedsLogin"}, admin=False)
    assert not m.needed(RUNNING, admin=False)
    assert not m.needed({"BackendState": "NeedsLogin"}, admin=True)   # налаштована Pi не відкривається в мережу


def test_login_starts_once_and_panel_link_goes_only_to_owner():
    status, starts = {"BackendState": "NeedsLogin", "AuthURL": "https://login.example/abc"}, []
    clock = Clock()
    mode = m.SetupMode(status_fn=lambda: status, start_login=lambda: starts.append(1), capability="k" * 43, clock=clock)
    owner = mode.login()
    mode.process = type("P", (), {"poll": lambda self: None})()   # вхід триває
    assert mode.login() == owner and len(starts) == 1
    assert mode.tailscale(owner)["auth_url"] == "https://login.example/abc"
    status.clear(); status.update(RUNNING)
    assert mode.tailscale(owner)["panel_url"] == "http://test-pi.example.ts.net:8766/?view=setup#" + "k" * 43
    assert "panel_url" not in mode.tailscale("someone-else") and "panel_url" not in mode.tailscale(None)
    assert not mode.finished()
    clock.now = m.LINGER_S + 1
    assert mode.finished()


def test_app_serves_page_status_and_static_without_secrets(tmp_path, monkeypatch):
    import server.setup_status as ss
    calls = []
    monkeypatch.setattr(ss, "collect", lambda root, db, token: calls.append(token) or
                        {"steps": [], "sources": {"env": [{"key": "TELEGRAM_BOT_TOKEN", "value": "задано"}]}, "ready": False})
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=123:secret\n")
    status = {"BackendState": "NeedsLogin"}
    mode = m.SetupMode(status_fn=lambda: status, start_login=lambda: None, capability="k" * 43)
    client = TestClient(m.create_app(mode, db_path=tmp_path / "x.db", root=tmp_path))
    assert "pages/setup.js" in client.get("/").text
    body = client.get("/api/setup").json()
    assert body["mode"] == "setup" and body["sources"]["env"] == [] and calls == ["123:secret"]
    assert "secret" not in client.get("/api/setup").text
    assert client.get("/js/pages/setup.js").status_code == 200
    assert client.get("/js/../../config.py").status_code == 404
    assert client.get("/api/../config.py").status_code == 404
    started = client.post("/api/setup/tailscale")
    assert started.status_code == 200 and m.COOKIE in started.cookies
    status.update(RUNNING)
    assert client.get("/api/setup/tailscale").json()["panel_url"].endswith("#" + "k" * 43)
    other = TestClient(m.create_app(mode, db_path=tmp_path / "x.db", root=tmp_path))
    assert "panel_url" not in other.get("/api/setup/tailscale").json()
