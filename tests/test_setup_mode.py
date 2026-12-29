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
    assert mode.tailscale(owner)["panel_url"] == "http://test-pi.example.ts.net:8766/?view=wizard#" + "k" * 43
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
    assert client.post("/api/setup/tailscale/done").status_code == 403 and not mode.finished()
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
    assert not mode.hand_over("192.168.1.5", "test-pi") and not mode.hand_over("100.64.0.3", "test-pi")
    assert not mode.hand_over("100.64.0.2", "evil.example") and not mode.finished()
    assert mode.hand_over("100.64.0.2", "test-pi") and mode.finished()   # панель відкрито: порт звільняємо одразу
    assert not link("100.64.0.2", "evil.example")          # чужий сайт, спрямований на адресу Pi


def test_wait_page_answers_503_until_setup_mode_takes_the_port(tmp_path):
    import importlib.machinery
    import importlib.util
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    path = m.ROOT / "deploy/image/stage-radio345/01-project/files/radio345-wait"
    loader = importlib.machinery.SourceFileLoader("radio345_wait", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("radio345_wait", loader))
    import sys
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    (tmp_path / "stage").write_text("Вмикаю служби\n", encoding="utf-8")
    assert module.stage(tmp_path / "stage") == "Вмикаю служби" and module.stage(tmp_path / "none") == "Запускаю систему"
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        with urllib.request.urlopen(f"{base}/?view=setup", timeout=5) as page:
            assert "готується" in page.read().decode()
        try:
            urllib.request.urlopen(f"{base}/api/setup", timeout=5)
            raise AssertionError("очікувався 503")
        except urllib.error.HTTPError as exc:
            assert exc.code == 503
    finally:
        server.shutdown()
        server.server_close()


def test_failed_login_is_reported_and_can_be_retried():
    import subprocess
    import sys
    mode = m.SetupMode(status_fn=lambda: {"BackendState": "NeedsLogin"}, capability="k" * 43)
    codes = iter(["import sys; sys.exit('Access denied: checkprefs access denied')", "import time; time.sleep(30)"])

    def start():
        mode.process = subprocess.Popen([sys.executable, "-c", next(codes)], stderr=subprocess.PIPE, text=True)
    mode.start_login = start
    owner = mode.login()
    mode.process.wait(10)
    failed = mode.tailscale(owner)
    assert failed["started"] is False and failed["error"].startswith("Access denied")
    assert mode.tailscale(None)["error"] == failed["error"], "текст не губиться після першого читання"
    mode.process.stderr.close()
    mode.login()
    try:
        again = mode.tailscale(owner)
        assert again["started"] is True and "error" not in again
    finally:
        mode.process.kill()
        mode.process.wait(10)
        mode.process.stderr.close()
