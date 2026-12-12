"""Контракт застосунків: старий клієнт працює, невідома версія дістає зрозумілу відмову."""
import json
import queue
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from shared import radio_stream as r


@pytest.fixture
def base():
    channel = SimpleNamespace(listeners=0)
    stream = SimpleNamespace(
        authorized=lambda ip: stream.allow, allow=True, transmit_enabled=False, session="s1", _tx_active=False, ptt_key=None, mode="watch",
        listener_allowed=lambda ip: stream.allow_listener, allow_listener=False,
        listeners=0, channels={"live": channel, "selected": channel}, history=lambda after: [],
        peers=SimpleNamespace(is_home=lambda ip: True, can_transmit=lambda ip: stream.allow), gate=SimpleNamespace(dropped=0), log=None,
        listener_sessions=r.ListenerSessions(),
        recent_radio_messages=lambda: ["synthetic-message"],
        mixer=SimpleNamespace(pending_s=0.0), clip_pcm=lambda i: None, on_air=lambda: False)
    stream.features = lambda: r.RadioStream.features(stream)
    server = ThreadingHTTPServer(("127.0.0.1", 0), r._handler_for(stream))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_address[1]}", stream=stream)
    server.shutdown()
    server.server_close()


def get(url, headers=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=5) as response:
            return response.status, dict(response.headers), json.load(response)
    except urllib.error.HTTPError as exc:
        body = exc.read()
        return exc.code, dict(exc.headers), json.loads(body) if body.startswith(b"{") else body


def test_version_lists_contract_and_features(base):
    status, headers, data = get(base.url + "/version")
    assert status == 200 and data["api"] == r.API_VERSION == int(headers["X-Radio345-Api"])
    assert r.API_VERSION in data["supported"] and "transmit" not in data["features"]
    base.stream.transmit_enabled = True
    assert "transmit" in get(base.url + "/version")[2]["features"]


def test_old_client_without_version_keeps_working(base):
    assert get(base.url + "/events?after=0")[0] == 200


@pytest.mark.parametrize("query,headers", [("&api=1", {}), ("", {"X-Radio345-Api": "1"})])
def test_supported_version_is_accepted(base, query, headers):
    assert get(base.url + "/events?after=0" + query, headers)[0] == 200


@pytest.mark.parametrize("query,headers", [("&api=99", {}), ("&api=x", {}), ("", {"X-Radio345-Api": "99"})])
def test_unknown_version_gets_clear_refusal_but_version_stays_readable(base, query, headers):
    status, _, data = get(base.url + "/events?after=0" + query, headers)
    assert status == 426 and data["error"] == "unsupported_api" and data["supported"] == list(r.API_SUPPORTED)
    assert get(base.url + "/version?api=99")[0] == 200


def test_foreign_device_does_not_learn_the_version(base):
    base.stream.allow = False
    assert get(base.url + "/version")[0] == 403


def test_events_fields_used_by_released_app_are_stable(base):
    fields = {"clips", "listeners", "live_listeners", "at_home", "transmit", "transmitting", "ptt_key",
              "pending_s", "mode", "session"}
    assert fields <= set(get(base.url + "/events")[2]), "прибирання поля — несумісна зміна: потрібна нова версія"


def test_active_beacon_identity_is_sent_only_to_owner(base, tmp_path, monkeypatch):
    marker = tmp_path / "beacon-id"
    monkeypatch.setattr(r, "published_path", lambda: marker)
    assert "home_beacon_id" not in get(base.url + "/events")[2]
    uuid = "00112233-4455-6677-8899-aabbccddeeff"
    marker.write_text(uuid + "\n")
    assert get(base.url + "/events")[2]["home_beacon_id"] == uuid
    base.stream.allow = False
    base.stream.allow_listener = True
    assert "home_beacon_id" not in get(base.url + "/events")[2]
    base.stream.allow = True
    marker.write_text("invalid")
    assert "home_beacon_id" not in get(base.url + "/events")[2]


def test_listener_can_only_read_live_and_minimal_events(base):
    base.stream.allow = False
    base.stream.allow_listener = True
    base.stream.transmit_enabled = True
    base.stream.history = lambda after: [{"caption": "синтетична фраза"}]
    assert get(base.url + "/events?api=1")[2] == {
        "clips": [], "transmit": False, "listener_only": True, "radio_messages": ["synthetic-message"],
    }
    request = urllib.request.Request(base.url + "/live.mp3", method="HEAD")
    with urllib.request.urlopen(request, timeout=5) as response:
        assert response.status == 200 and response.headers["Content-Type"] == "audio/mpeg"
    for path in ("/version", "/selection", "/clip/1.mp3", "/stream.mp3", "/transmit", "/unknown"):
        assert get(base.url + path)[0] == 403


def test_listener_revocation_closes_an_open_stream(base, monkeypatch):
    monkeypatch.setattr(r.TailnetPeers, "LISTENER_TTL_S", 0.05)
    base.stream.allow = False
    base.stream.allow_listener = True
    frames = queue.Queue()
    base.stream.channels["live"] = SimpleNamespace(
        name="live",
        add_client=lambda burst_s=None: frames, has_client=lambda q: True, drop_client=lambda q: None,
    )
    with urllib.request.urlopen(base.url + "/live.mp3", timeout=2) as response:
        frames.put(b"a")
        assert response.read(1) == b"a"
        base.stream.allow_listener = False
        assert response.read(1) == b""
    assert get(base.url + "/events")[0] == 403
