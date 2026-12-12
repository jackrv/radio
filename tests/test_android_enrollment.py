import io
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from email.message import Message
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from server.access_requests import register_request
from server.api import android_enrollment as api
from server.api.app import create_app
from server.management.users import list_users, write_user
from server.radio_access import serve
from shared import android_enrollment as enrollment
from shared import radio_stream
from shared.paths import place
from shared.radio_access import RadioAccessClient, socket_path
from shared.user_store import bootstrap_admin, create_user, init_users_db


def setup_users(path):
    init_users_db(path)
    bootstrap_admin(path, 1001)
    create_user(path, 1001, 2002)


def test_claim_then_bind_then_revoke(tmp_path, monkeypatch, request):
    db_path = tmp_path / "events.db"
    setup_users(db_path)
    from shared.runtime_settings import write_runtime_settings
    write_runtime_settings(db_path, {"RADIO345_ANDROID_URL": "https://radio.example",
                                     "RADIO345_ANDROID_CERT_SHA256": ":".join(["A0"] * 32),
                                     "RADIO345_ANDROID_OAUTH_ID": "client", "RADIO345_ANDROID_OAUTH_SECRET": "secret"}, 0)
    keys = []

    def mint(client_id, secret):
        assert (client_id, secret) == ("client", "secret")
        keys.append(1)
        return "tskey-auth-test"

    monkeypatch.setattr(api, "mint_key", mint)
    client = TestClient(create_app(db_path, "bot-token"))
    assert client.get("/.well-known/assetlinks.json").json()[0]["target"]["package_name"] == "ua.radio345"
    page = client.get("/android/connect")
    assert 'frame-ancestors' in page.headers["Content-Security-Policy"]
    assert "style-src 'self'" in page.headers["Content-Security-Policy"]
    assert 'href="/android/connect.css"' in page.text
    assert client.get("/android/connect.css").headers["Content-Type"].startswith("text/css")
    assert "Завантажити APK" in page.text
    assert client.get("/android/download").text == page.text
    script = client.get("/android/connect.js").text
    assert "S.browser_fallback_url=" in script and "'/android/download#'" in script
    assert enrollment.issue(db_path, 3003) is None
    token = enrollment.issue(db_path, 2002)
    assert not enrollment.bind(db_path, token, "node-one")

    download = "/android/apk?code=" + sha256(token.encode()).hexdigest()
    expired = client.get("/android/apk")
    assert expired.status_code == 410
    assert 'href="/android/connect.css"' in expired.text
    assert "Надішліть /start у Telegram" in expired.text
    assert client.get(download).status_code == 503
    apk = place(tmp_path, ".local-android-apk")
    apk.write_bytes(b"synthetic APK")
    response = client.get(download)
    assert response.content == b"synthetic APK"
    assert response.headers["Content-Type"] == "application/vnd.android.package-archive"
    assert response.headers["Content-Disposition"] == 'attachment; filename="Radio345.apk"'
    assert response.headers["Cache-Control"] == "no-store"
    assert client.get("/android/apk", params={"code": token}).status_code == 410

    auth = {"Authorization": f"Bearer {token}"}
    assert client.post("/android/claim").status_code == 401
    assert client.post("/android/claim", headers={"Authorization": "Bearer " + download.rsplit("=", 1)[1]}).status_code == 401
    response = client.post("/android/claim", headers=auth)
    assert response.json() == {"auth_key": "tskey-auth-test"}
    assert response.headers["Cache-Control"] == "no-store"
    assert client.post("/android/claim", headers=auth).status_code == 410
    assert client.get(download).status_code == 410
    assert len(keys) == 1

    status = {"Self": {"UserID": 1}, "Peer": {
        "tagged": {"TailscaleIPs": ["100.64.0.5"], "ID": "node-one", "UserID": 1,
                   "Tags": [enrollment.TAG], "InNetworkMap": True},
        "untagged": {"TailscaleIPs": ["100.64.0.6"], "ID": "node-two", "UserID": 2,
                     "InNetworkMap": True},
    }}
    resources = ExitStack()
    request.addfinalizer(resources.close)
    path = socket_path(Path(resources.enter_context(TemporaryDirectory(prefix="r345-"))))
    sockets = resources.enter_context(ExitStack())
    sockets.enter_context(serve(path, db_path))
    access = RadioAccessClient(path)
    peers = radio_stream.TailnetPeers(lambda: status, listener_snapshot_fn=access.snapshot)
    stream = radio_stream.RadioStream(sample_rate=16000, host="127.0.0.1", port=0, peers=peers,
                                    android_bind=access.bind)

    def radio_request(method, path, addr):
        handler = object.__new__(radio_stream._handler_for(stream))
        handler.path, handler.client_address, handler.command = path, (addr, 1234), method
        handler.headers = Message()
        handler.headers["Authorization"] = auth["Authorization"]
        handler.wfile = io.BytesIO()
        handler.send_response = lambda code: setattr(handler, "status", code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        getattr(handler, f"do_{method}")()
        return handler.status, handler.wfile.getvalue()

    tagged, untagged = "100.64.0.5", "100.64.0.6"
    assert radio_request("GET", "/events", tagged)[0] == 403
    assert radio_request("POST", "/android/activate", untagged)[0] == 403
    assert radio_request("POST", "/android/activate", tagged)[0] == 204
    assert radio_request("POST", "/android/activate", tagged)[0] == 204
    assert not enrollment.bind(db_path, token, "node-two")
    code, body = radio_request("GET", "/events", tagged)
    assert code == 200 and json.loads(body)["listener_only"] is True
    for route in ("/transmit", "/selection", "/stream.mp3"):
        assert radio_request("GET", route, tagged)[0] == 403
    sockets.close()
    peers.refresh_listener_access()
    assert radio_request("GET", "/events", tagged)[0] == 403
    assert radio_request("GET", "/events", "127.0.0.1")[0] == 200
    assert radio_request("POST", "/android/activate", tagged)[0] == 503
    sockets.enter_context(serve(path, db_path))
    peers.refresh_listener_access()
    assert radio_request("GET", "/events", tagged)[0] == 200
    viewer = next(u for u in list_users(db_path, 1001)["items"] if u["user_id"] == "2002")
    assert viewer["android_connected"] and viewer["android_listen"]
    pending = enrollment.issue(db_path, 2002)
    pending_download = sha256(pending.encode()).hexdigest()
    write_user(db_path, 1001, 2002, "viewer", True, viewer["version"], android_listen=False)
    assert register_request(db_path, {"id": 2002}) == ("member", "viewer")
    assert enrollment.issue(db_path, 2002) is None
    assert client.get("/android/apk", params={"code": pending_download}).status_code == 410
    assert client.post("/android/claim", headers={"Authorization": f"Bearer {pending}"}).status_code == 410
    peers.refresh_listener_access()
    assert radio_request("GET", "/events", tagged)[0] == 403
    viewer = next(u for u in list_users(db_path, 1001)["items"] if u["user_id"] == "2002")
    assert viewer["android_connected"] and not viewer["android_listen"]
    write_user(db_path, 1001, 2002, "viewer", True, viewer["version"], android_listen=True)
    peers.refresh_listener_access()
    assert radio_request("GET", "/events", tagged)[0] == 200
    viewer = next(u for u in list_users(db_path, 1001)["items"] if u["user_id"] == "2002")
    write_user(db_path, 1001, 2002, "viewer", False, viewer["version"])
    peers.refresh_listener_access()
    assert radio_request("GET", "/events", tagged)[0] == 403
    assert enrollment.issue(db_path, 2002) is None


def test_single_claim_and_multiple_devices(tmp_path):
    db_path = tmp_path / "events.db"
    setup_users(db_path)
    old_token = enrollment.issue(db_path, 2002)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: enrollment.claim(db_path, old_token), range(2)))
    assert sorted(results) == [False, True]
    assert enrollment.bind(db_path, old_token, "node-one")
    new_token = enrollment.issue(db_path, 2002)
    assert enrollment.claim(db_path, new_token)
    assert enrollment.active_nodes(db_path) == {"node-one"}
    assert not enrollment.bind(db_path, old_token, "node-two")
    assert enrollment.bind(db_path, new_token, "node-two")
    assert enrollment.active_nodes(db_path) == {"node-one", "node-two"}


def test_claim_can_retry_failed_key_and_rejects_expiration(tmp_path, monkeypatch):
    db_path = tmp_path / "events.db"
    setup_users(db_path)
    monkeypatch.setattr(enrollment.time, "time", lambda: 1000)
    token = enrollment.issue(db_path, 2002)
    assert enrollment.claim(db_path, token)
    enrollment.release_failed_claim(db_path, token)
    assert enrollment.claim(db_path, token)
    enrollment.release_failed_claim(db_path, token)
    monkeypatch.setattr(enrollment.time, "time", lambda: 1000 + enrollment.LIFETIME)
    assert not enrollment.claim(db_path, token)
    assert not enrollment.bind(db_path, token, "node-one")
