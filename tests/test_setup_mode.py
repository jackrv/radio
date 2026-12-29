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
    from shared.bot_settings import save_token
    token = "123456789:" + "s" * 35
    save_token(tmp_path / "x.db", token)
    monkeypatch.setattr(ss, "collect", lambda root, db, token: calls.append(token) or {"steps": [], "ready": False})
    status = {"BackendState": "NeedsLogin"}
    mode = m.SetupMode(status_fn=lambda: status, start_login=lambda: None, capability="k" * 43)
    client = TestClient(m.create_app(mode, db_path=tmp_path / "x.db", root=tmp_path))
    assert "pages/setup.js" in client.get("/").text
    body = client.get("/api/setup").json()
    assert body["mode"] == "setup" and calls == [token]
    assert "sssss" not in client.get("/api/setup").text
    assert client.get("/js/pages/setup.js").status_code == 200
    assert client.get("/js/../../config.py").status_code == 404
    assert client.get("/api/../config.py").status_code == 404
    started = client.post("/api/setup/tailscale")
    assert started.status_code == 200 and m.COOKIE in started.cookies
    status.update(RUNNING)
    assert client.get("/api/setup/tailscale").json()["panel_url"].endswith("#" + "k" * 43)
    other = TestClient(m.create_app(mode, db_path=tmp_path / "x.db", root=tmp_path))
    assert "panel_url" not in other.get("/api/setup/tailscale").json()


def test_owner_tailnet_device_gets_panel_link_without_the_original_tab():
    status = {"BackendState": "Running",
              "Self": {"DNSName": "test-pi.example.ts.net.", "UserID": 7, "TailscaleIPs": ["100.64.0.1"]},
              "Peer": {"a": {"UserID": 7, "TailscaleIPs": ["100.64.0.2"]}, "b": {"UserID": 8, "TailscaleIPs": ["100.64.0.3"]}}}
    mode = m.SetupMode(status_fn=lambda: status, start_login=lambda: None, capability="k" * 43)
    link = lambda ip, host="test-pi.example.ts.net": mode.tailscale(None, ip, host).get("panel_url")
    assert link("100.64.0.2").endswith("#" + "k" * 43) and link("100.64.0.2", "test-pi")
    assert not link("100.64.0.3")                          # чужий обліковий запис
    assert not link("192.168.1.5") and not link("100.64.0.1")   # домашня мережа, сама Pi
    assert not link("100.64.0.2", "evil.example")          # чужий сайт, спрямований на адресу Pi
