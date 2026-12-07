import pytest

from shared.listener_sessions import ListenerSessions
from shared import android_enrollment as enrollment
from shared.radio_stream import TailnetPeers
from shared.user_store import init_users_db, bootstrap_admin, create_user
from shared.user_radio_permissions import enrich_connections, rights_snapshot
from server.management.users import list_users, write_user
from server.flow import PHONE_MODEL


def test_connections_merge_and_keep_start_until_last_connection_closes():
    now = [10.0]
    sessions = ListenerSessions(lambda: now[0], lambda: 1000 + now[0])
    a = sessions.add("100.64.0.2", "live")
    now[0] = 15
    b = sessions.add("100.64.0.2", "selected")
    c = sessions.add("100.64.0.3", "live")
    assert len(sessions.snapshot()) == 2
    first = sessions.snapshot()[0]
    assert first["connections"] == 2 and first["channels"] == ["live", "selected"]
    sessions.drop(a)
    now[0] = 20
    assert sessions.snapshot()[0]["duration_s"] == 10
    assert sessions.snapshot()[0]["started_at"] == 1010
    sessions.drop(b); sessions.drop(c)
    assert sessions.snapshot() == []
    sessions.drop(c)


def test_ipv4_and_ipv6_connections_merge_by_tailscale_node():
    scope = {}
    exec(PHONE_MODEL, scope)
    result = scope["connected_devices"]({"Peer": {"a": {"ID": "node", "HostName": "Test phone",
        "TailscaleIPs": ["100.64.0.2", "fd7a:115c:a1e0::2"]}}}, [
        {"address": "100.64.0.2", "started_at": 100, "duration_s": 20, "channels": ["live"]},
        {"address": "fd7a:115c:a1e0::2", "started_at": 105, "duration_s": 15, "channels": ["live"]}])
    assert len(result) == 1 and result[0]["connections"] == 2
    assert result[0]["started_at"] == 100 and result[0]["duration_s"] == 20
    assert "address" not in result[0]


def test_enrollment_identity_and_separate_transmit_permission(tmp_path):
    path = tmp_path / "users.db"
    init_users_db(path); bootstrap_admin(path, 1001); create_user(path, 1001, 2002)
    token = enrollment.issue(path, 2002)
    assert enrollment.claim(path, token) and enrollment.bind(path, token, "phone")
    assert rights_snapshot(path)["nodes"]["phone"]["transmit"] is False
    user = next(u for u in list_users(path, 1001)["items"] if u["user_id"] == "2002")
    write_user(path, 1001, 2002, "viewer", True, user["version"], display_name="Test user", radio_transmit=True)
    assert rights_snapshot(path)["nodes"]["phone"]["transmit"] is True
    found = enrich_connections(path, [{"id": "phone"}, {"id": "unknown"}])
    assert found[0]["user_name"] == "Test user" and found[0]["user_id"] == "2002"
    assert found[1]["user_id"] is None
    with pytest.raises(PermissionError):
        write_user(path, 2002, 2002, "viewer", True, user["version"], radio_transmit=True)
    current = next(u for u in list_users(path, 1001)["items"] if u["user_id"] == "2002")
    write_user(path, 1001, 2002, "viewer", False, current["version"])
    assert rights_snapshot(path)["nodes"]["phone"]["transmit"] is False


def test_transmit_defaults_closed_for_guest_and_fails_closed_on_socket_error():
    status = {"Self": {"UserID": 1}, "Peer": {"p": {"ID": "phone", "UserID": 2,
        "TailscaleIPs": ["100.64.0.2"], "Tags": [enrollment.TAG], "InNetworkMap": True}}}
    rights = {"nodes": {"phone": {"enabled": True, "transmit": False}}}
    peers = TailnetPeers(lambda: status, rights_snapshot_fn=lambda: rights)
    peers.LISTENER_TTL_S = 0
    assert not peers.can_transmit("100.64.0.2")
    rights["nodes"]["phone"]["transmit"] = True
    assert peers.can_transmit("100.64.0.2")
    rights["nodes"]["phone"]["enabled"] = False
    assert not peers.can_transmit("100.64.0.2")
    def fail():
        raise OSError("offline")
    peers.rights_snapshot_fn = fail
    assert not peers.can_transmit("100.64.0.2")


def test_connection_list_is_private_even_when_guest_can_transmit():
    import io
    import json
    from email.message import Message
    from shared import radio_stream as rs
    status = {"Self": {"UserID": 1}, "Peer": {"p": {"ID": "phone", "UserID": 2,
        "TailscaleIPs": ["100.64.0.2"], "Tags": [enrollment.TAG], "InNetworkMap": True}}}
    peers = TailnetPeers(lambda: status, listener_snapshot_fn=lambda: ({}, {"phone"}),
                        rights_snapshot_fn=lambda: {"nodes": {"phone": {"enabled": True, "transmit": True}}})
    stream = rs.RadioStream(sample_rate=16000, host="127.0.0.1", port=0, peers=peers, transmit=True)
    def get(path):
        handler = object.__new__(rs._handler_for(stream))
        handler.path, handler.client_address, handler.command = path, ("100.64.0.2", 1234), "GET"
        handler.headers, handler.wfile = Message(), io.BytesIO()
        handler.send_response = lambda code: setattr(handler, "status", code)
        handler.send_header = lambda *args: None
        handler.end_headers = lambda: None
        handler.do_GET()
        return handler.status, handler.wfile.getvalue()
    code, body = get("/events")
    assert code == 200 and json.loads(body)["transmit"] is True
    assert json.loads(body)["clips"] == []
    for path in ("/connections", "/selection", "/stream.mp3"):
        assert get(path)[0] == 403


def test_actual_audio_connections_disappear_after_disconnect():
    import json
    import shutil
    import time
    import urllib.request
    from shared import radio_stream as rs
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg unavailable")
    stream = rs.RadioStream(sample_rate=16000, host="127.0.0.1", port=0).start()
    responses = []
    try:
        base = "http://127.0.0.1:%d" % stream._server.server_address[1]
        for route in ("/live.mp3", "/stream.mp3"):
            response = urllib.request.urlopen(base + route, timeout=5)
            responses.append(response)
            response.read(32)
        with urllib.request.urlopen(base + "/connections", timeout=5) as response:
            sessions = json.load(response)["items"]
        assert len(sessions) == 1 and sessions[0]["connections"] == 2
        for response in responses:
            response.close()
        deadline = time.monotonic() + 8
        while stream.listener_sessions.snapshot() and time.monotonic() < deadline:
            time.sleep(.05)
        assert stream.listener_sessions.snapshot() == []
    finally:
        for response in responses:
            response.close()
        stream.stop()
