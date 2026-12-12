import hashlib
import json
import shutil
import threading
import time
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from shared import radio_stream as rs

SR = 16000


def tone(seconds, value=1000):
    return int(value).to_bytes(2, "little", signed=True) * int(SR * seconds)


def test_mixer_plays_clips_then_silence_and_drops_oldest_backlog(monkeypatch):
    monkeypatch.setattr(rs, "MAX_PENDING_S", 0.25)
    mixer = rs.ClipMixer(SR)
    assert mixer.next_chunk() == bytes(mixer.chunk_bytes)
    mixer.add(tone(0.15, 1))
    mixer.add(tone(0.15, 2))  # разом 0.3 с > 0.25 с: найстаріша фраза відкидається
    assert mixer.dropped == 1
    first = mixer.next_chunk()
    assert first == tone(0.1, 2)
    second = mixer.next_chunk()
    assert second[: len(tone(0.05))] == tone(0.05, 2)
    assert second[len(tone(0.05)):] == bytes(len(tone(0.05)))


@pytest.mark.parametrize("address, allowed", [
    ("127.0.0.1", True), ("::1", True), ("100.101.102.103", True),
    ("fd7a:115c:a1e0::1", True), ("::ffff:100.64.0.5", True),
    ("192.168.1.10", False), ("8.8.8.8", False), ("junk", False),
])
def test_only_loopback_and_tailnet_clients(address, allowed):
    assert rs.client_allowed(address) is allowed


def test_start_refuses_unspecified_host_and_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("RADIO_STREAM", raising=False)
    log = Mock()
    cfg = SimpleNamespace(RADIO_STREAM_ENABLED=False, RADIO_STREAM_HOST="0.0.0.0", RADIO_STREAM_PORT=0,
                          RADIO_STREAM_MODE="watch", SR=SR)
    assert rs.start_radio_stream(cfg, log) is None
    monkeypatch.setenv("RADIO_STREAM", "1")
    monkeypatch.setattr(rs.shutil, "which", lambda name: "/usr/bin/" + name)
    assert rs.start_radio_stream(cfg, log) is None
    assert log.error.called
    assert not (tmp_path / "t").exists()


def make_processor(stream, select=lambda _: []):
    from shared.callsigns import Callsigns, command_dictionary
    from server.event_processor import EventProcessor
    return EventProcessor(
        callsigns=Callsigns.from_lines([]), commands=command_dictionary(["грім 022"]),
        watch=Callsigns.from_lines([]), short_garbage=set(), save_event=Mock(return_value=1),
        telegram_service=Mock(), fresh=lambda _: True, select_recipients=select,
        db_path="unused.db", log_callsigns_only=True, log=Mock(), radio_stream=stream,
    )


def test_processor_publishes_by_mode_without_telegram_recipients():
    stream = Mock(mode="commands")
    stream.wants.side_effect = lambda wants: wants(stream.mode)
    make_processor(stream).process("грім 022 прийом", b"\1\0" * 10)
    pcm, caption = stream.publish.call_args.args
    assert pcm == b"\1\0" * 10
    assert caption.startswith("Подія: Ефір") and "ГРІМ" in caption

    quiet = Mock(mode="watch")
    quiet.wants.side_effect = lambda wants: wants(quiet.mode)
    make_processor(quiet).process("грім 022 прийом", b"\0\0")
    assert not quiet.publish.called


def test_stream_failure_does_not_block_telegram():
    stream = Mock()
    stream.wants.side_effect = RuntimeError("synthetic")
    recipients = [{"chat_id": 1, "role": "admin", "mode": "all"}]
    processor = make_processor(stream, select=lambda _: recipients)
    processor.process("грім 022 прийом", b"\0\0")
    assert processor.telegram_service.notify.called


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg недоступний")
def test_http_stream_events_and_clip_on_loopback():
    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0).start()
    try:
        base = "http://127.0.0.1:%d" % stream._server.server_address[1]
        with pytest.raises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(base + "/", timeout=5)
        assert missing.value.code == 404  # сторінки для Safari більше немає
        stream.peers.is_owner = lambda address: False
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(base + "/events", timeout=5)
        assert denied.value.code == 403
        stream.peers.is_owner = lambda address: True

        with pytest.raises(urllib.error.HTTPError) as removed:
            urllib.request.urlopen(base + "/live-clean.mp3", timeout=5)
        assert removed.value.code == 404

        stream.publish_radio_message()
        clip_id = stream.publish(tone(0.5), "Подія: Ефір\n\nсинтетична фраза")
        events = json.load(urllib.request.urlopen(base + "/events", timeout=5))
        assert len(events["radio_messages"]) == 1
        assert json.load(urllib.request.urlopen(base + "/events?after=999", timeout=5))["radio_messages"] == events["radio_messages"]
        assert [c["caption"] for c in events["clips"]] == ["Подія: Ефір\n\nсинтетична фраза"]
        assert "pcm" not in events["clips"][0]
        clip = urllib.request.urlopen(base + f"/clip/{clip_id}.mp3", timeout=10).read()
        assert len(clip) > 500

        live = urllib.request.urlopen(base + "/stream.mp3", timeout=10)
        assert live.headers["Content-Type"] == "audio/mpeg"
        data, deadline = b"", time.monotonic() + 8
        while len(data) < 2000 and time.monotonic() < deadline:
            data += live.read1(4096)
        assert len(data) >= 2000
        assert stream.listeners == 1
        live.close()
    finally:
        stream.stop()


def test_supervisor_feeds_live_speech_with_preroll_and_isolates_errors():
    from server.supervisor import ApplicationSupervisor
    sent = []
    sup = ApplicationSupervisor.__new__(ApplicationSupervisor)
    sup.on_live_audio = lambda pcm, phase: sent.append((pcm, phase))
    seg = SimpleNamespace(in_speech=False, voiced=[])
    sup._feed_live(b"a", False, seg)                       # тиша — нічого
    seg.in_speech, seg.voiced = True, [b"p1", b"p2", b"s"]
    sup._feed_live(b"s", False, seg)                       # початок: preroll + кадр
    sup._feed_live(b"t", True, seg)                        # усередині
    seg.in_speech = False
    sup._feed_live(b"u", True, seg)                        # останній кадр сегмента
    sup._feed_live(b"v", False, seg)
    assert sent == [(b"p1p2s", "start"), (b"t", "frame"), (b"u", "end")]
    sup.on_live_audio = Mock(side_effect=RuntimeError("synthetic"))
    seg.in_speech = True
    sup._feed_live(b"w", True, seg)                        # не піднімає виняток


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg недоступний")
def test_live_channel_streams_separately():
    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0).start()
    try:
        base = "http://127.0.0.1:%d" % stream._server.server_address[1]
        live = urllib.request.urlopen(base + "/live.mp3", timeout=10)
        stream.live_audio(tone(0.3))
        data, deadline = b"", time.monotonic() + 8
        while len(data) < 2000 and time.monotonic() < deadline:
            data += live.read1(4096)
        assert len(data) >= 2000
        events = json.load(urllib.request.urlopen(base + "/events", timeout=5))
        assert events["live_listeners"] == 1 and events["clips"] == []
        live.close()
    finally:
        stream.stop()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg недоступний")
def test_new_listener_gets_burst_of_recent_audio():
    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0).start()
    try:
        time.sleep(2.0)  # накопичити запас
        base = "http://127.0.0.1:%d" % stream._server.server_address[1]
        live = urllib.request.urlopen(base + "/live.mp3", timeout=10)
        started = time.monotonic()
        data = b""
        while len(data) < int(rs.BYTES_PER_S * 1.2) and time.monotonic() - started < 5:
            data += live.read1(4096)
        # Запас приходить одразу, а не за реальний час (~1,2 с).
        assert time.monotonic() - started < 0.5
        live.close()
    finally:
        stream.stop()








def _status():
    return {
        "Self": {"UserID": 7, "TailscaleIPs": ["100.64.0.1"]},
        "Peer": {
            "a": {"UserID": 7, "TailscaleIPs": ["100.64.0.2", "fd7a:115c:a1e0::2"], "CurAddr": "192.168.1.20:41641"},
            "b": {"UserID": 7, "TailscaleIPs": ["100.64.0.3"], "CurAddr": "8.8.8.8:41641"},
            "c": {"UserID": 9, "TailscaleIPs": ["100.64.0.4"], "CurAddr": "192.168.1.21:41641"},
        },
    }


def test_tailnet_peers_home_uses_direct_private_path():
    peers = rs.TailnetPeers(_status)
    assert peers.is_home("100.64.0.2") is True
    assert peers.is_home("100.64.0.3") is False
    assert peers.is_home("100.64.0.9") is False
    broken = rs.TailnetPeers(lambda: (_ for _ in ()).throw(OSError("synthetic")))
    assert broken.is_home("100.64.0.2") is False


def test_tailnet_peers_home_refreshes_before_owner_cache_expires(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(rs.time, "monotonic", lambda: clock[0])
    status = _status()
    calls = []
    peers = rs.TailnetPeers(lambda: calls.append(clock[0]) or status)
    address = "100.64.0.2"

    assert peers.is_home(address) is True
    status["Peer"]["a"]["CurAddr"] = ""
    clock[0] += 2
    assert peers.is_home(address) is True
    clock[0] += 1
    assert peers.is_owner(address) is True
    assert len(calls) == 1
    assert peers.is_home(address) is False

    status["Peer"]["a"]["CurAddr"] = "192.168.1.20:41641"
    clock[0] += 3
    assert peers.is_home(address) is True
    assert calls == [1000.0, 1003.0, 1006.0]


def test_tailnet_peers_owner_only_same_account():
    peers = rs.TailnetPeers(_status)
    assert peers.is_owner("100.64.0.2") is True
    assert peers.is_owner("fd7a:115c:a1e0::2") is True
    assert peers.is_owner("::ffff:100.64.0.3") is True
    assert peers.is_owner("100.64.0.1") is True        # сам вузол
    assert peers.is_owner("127.0.0.1") is True
    assert peers.is_owner("100.64.0.4") is False       # пристрій іншого облікового запису (shared)
    assert peers.is_owner("100.64.0.9") is False
    assert peers.is_owner("junk") is False
    assert rs.TailnetPeers(lambda: {}).is_owner("100.64.0.2") is False
    broken = rs.TailnetPeers(lambda: (_ for _ in ()).throw(OSError("synthetic")))
    assert broken.is_owner("100.64.0.2") is False


def test_tailnet_listeners_require_explicit_login_and_current_peer():
    status = _status()
    status["User"] = {"9": {"LoginName": "listener@example.invalid"}}
    status["Peer"]["c"]["InNetworkMap"] = True
    peers = rs.TailnetPeers(lambda: status, listener_logins=("listener@example.invalid",))
    assert peers.is_listener("100.64.0.4")
    assert not peers.is_owner("100.64.0.4")
    assert not peers.is_listener("100.64.0.2")
    assert not rs.TailnetPeers(lambda: status).is_listener("100.64.0.4")
    status["Peer"]["c"]["InNetworkMap"] = False
    peers = rs.TailnetPeers(lambda: status, listener_logins=("listener@example.invalid",))
    assert not peers.is_listener("100.64.0.4")


def test_tailnet_peers_refreshes_unknown_address_rate_limited(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(rs.time, "monotonic", lambda: clock[0])
    calls, status = [], {"Self": {"UserID": 7}, "Peer": {}}
    peers = rs.TailnetPeers(lambda: calls.append(1) or status)
    assert peers.is_owner("100.64.0.2") is False
    status = {"Self": {"UserID": 7}, "Peer": {"a": {"UserID": 7, "TailscaleIPs": ["100.64.0.2"]}}}
    clock[0] += 1
    assert peers.is_owner("100.64.0.2") is False and len(calls) == 1   # не частіше ніж раз на 2 с
    clock[0] += 2
    assert peers.is_owner("100.64.0.2") is True and len(calls) == 2
    assert peers.is_owner("100.64.0.2") is True and len(calls) == 2    # відомий — з кешу


def test_unknown_self_account_denies_everyone():
    peers = rs.TailnetPeers(lambda: {"Peer": {"a": {"TailscaleIPs": ["100.64.0.2"]}}})
    assert peers.is_owner("100.64.0.2") is False


def _ws_client_frame(opcode, payload, mask=b"\x01\x02\x03\x04"):
    head = bytes([0x80 | opcode])
    n = len(payload)
    if n < 126:
        head += bytes([0x80 | n])
    else:
        head += bytes([0x80 | 126]) + n.to_bytes(2, "big")
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg недоступний")
def test_transmit_websocket_plays_pcm_and_mutes_receiver_input():
    import socket
    played = []

    class FakePlayer:
        def __init__(self, sample_rate):
            pass
        def __enter__(self):
            return played.append
        def __exit__(self, *exc):
            return False

    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0,
                            transmit=True, player_factory=FakePlayer).start()
    try:
        port = stream._server.server_address[1]
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        sock.sendall(("GET /transmit HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\n"
                      "Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                      "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        reply = sock.recv(1024).decode()
        assert reply.startswith("HTTP/1.1 101") and "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in reply
        chunk = tone(0.1, 500)
        sock.sendall(_ws_client_frame(0x2, chunk) * 3)
        deadline = time.monotonic() + 3
        while len(played) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert played == [chunk] * 3
        assert stream.input_muted()
        sock.sendall(_ws_client_frame(0x8, b"\x03\xe8"))
        sock.recv(16)
        sock.close()
        deadline = time.monotonic() + 3
        while stream._tx_active and time.monotonic() < deadline:
            time.sleep(0.02)
        assert stream.input_muted()          # хвіст TX_TAIL_S
        time.sleep(rs.TX_TAIL_S + 0.1)
        assert not stream.input_muted()
    finally:
        stream.stop()


def test_transmit_disabled_by_default_and_supervisor_drops_muted_input():
    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0)
    assert stream.transmit_enabled is False and stream.input_muted() is False
    from server.supervisor import ApplicationSupervisor
    sup = ApplicationSupervisor.__new__(ApplicationSupervisor)
    sup.input_muted = Mock(side_effect=RuntimeError("synthetic"))
    assert sup._input_is_muted() is False


def test_shared_speaker_stays_open_between_sessions(monkeypatch):
    opened = []

    class FakeOut:
        def __init__(self, **kw):
            opened.append(self)
            self.closed = False
        def start(self): pass
        def write(self, data): pass
        def stop(self): pass
        def close(self): self.closed = True

    import types
    monkeypatch.setitem(__import__("sys").modules, "sounddevice", types.SimpleNamespace(RawOutputStream=FakeOut))
    speaker = rs.SharedSpeaker(idle_s=0.2)
    with speaker(SR) as play:
        play(b"\0\0")
    with speaker(SR) as play:
        play(b"\0\0")
    assert len(opened) == 1 and not opened[0].closed
    time.sleep(0.4)
    assert opened[0].closed and speaker.out is None


def test_null_output_transmits_into_nothing_and_never_presses_key(monkeypatch):
    import logging
    from types import SimpleNamespace
    from shared import ptt_key, radio_stream as rs
    made, specs = {}, []

    class Stream:
        def __init__(self, **kwargs):
            made.update(kwargs)

        def start(self):
            return self
    monkeypatch.setattr(rs, "RadioStream", Stream)
    # Кодувальник тут не запускається: тест не має залежати від ffmpeg (у CI його немає).
    monkeypatch.setattr(rs.shutil, "which", lambda name: f"/usr/bin/{name}")
    original = ptt_key.make_key
    monkeypatch.setattr(ptt_key, "make_key", lambda spec: (specs.append(spec), original("none"))[1])
    monkeypatch.setenv("RADIO_OUTPUT_DEVICE", "null")
    monkeypatch.setenv("RADIO_PTT", "gpio:17")
    config = SimpleNamespace(SR=16000, RADIO_STREAM_MODE="watch", RADIO_STREAM_HOST="127.0.0.1", RADIO_STREAM_PORT=0,
                             RADIO_STREAM_TRANSMIT=True, RADIO_STREAM_ENABLED=True)
    assert rs.start_radio_stream(config, logging.getLogger("t"), force=True) is not None
    assert isinstance(made["player_factory"], rs.NullOutput) and specs == ["none"]
    with made["player_factory"](16000) as play:
        assert play(b"\0\0" * 320) is None
    monkeypatch.setenv("RADIO_OUTPUT_DEVICE", "Synthetic")
    rs.start_radio_stream(config, logging.getLogger("t"), force=True)
    assert isinstance(made["player_factory"], rs.SharedSpeaker) and specs[-1] == "gpio:17"


def test_channel_keeps_longer_burst_only_on_request():
    channel = rs._Channel("live", SR, 1.0, None, burst_s=1.0, keep_s=3.0)
    chunk = b"x" * 1000
    for _ in range(20):  # 5 с звуку: лишається лише запас на 3 с
        channel.recent.append(chunk)
        channel.recent_bytes += len(chunk)
        while channel.recent and channel.recent_bytes - len(channel.recent[0]) >= channel.keep_bytes:
            channel.recent_bytes -= len(channel.recent.popleft())

    def queued(q):
        return sum(len(q.get_nowait()) for _ in range(q.qsize()))

    assert queued(channel.add_client()) == rs.BYTES_PER_S
    assert queued(channel.add_client(3.0)) == 3 * rs.BYTES_PER_S
    assert queued(channel.add_client(60.0)) == 3 * rs.BYTES_PER_S


def test_air_wait_returns_on_phrase_start_end_and_new_events():
    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0)
    state = stream.air_state()
    assert state == {"seq": 0, "on_air": False, "events": 0}
    started = time.monotonic()
    assert stream.wait_air(state, 0.3) == state  # без змін — до тайм-ауту
    assert time.monotonic() - started >= 0.25

    import threading
    threading.Timer(0.1, lambda: stream.live_audio(tone(0.1), "start")).start()
    state = stream.wait_air(state, 5)
    assert state["seq"] == 1 and state["on_air"]
    threading.Timer(0.1, lambda: stream.live_audio(tone(0.1), "end")).start()
    state = stream.wait_air(state, 5)
    assert state["seq"] == 1 and not state["on_air"]
    stream.publish_radio_message()
    assert stream.wait_air(state, 5)["events"] == 1


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg недоступний")
def test_air_endpoint_long_polls_for_listener():
    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0).start()
    try:
        base = "http://127.0.0.1:%d" % stream._server.server_address[1]
        assert "air_wait" in json.load(urllib.request.urlopen(base + "/version", timeout=5))["features"]
        state = json.load(urllib.request.urlopen(base + "/air", timeout=5))
        assert state == {"seq": 0, "on_air": False, "events": 0}
        import threading
        threading.Timer(0.2, lambda: stream.live_audio(tone(0.1), "start")).start()
        started = time.monotonic()
        state = json.load(urllib.request.urlopen(base + "/air?seq=0&on_air=0&events=0&wait=10", timeout=15))
        assert state["seq"] == 1 and time.monotonic() - started < 3
        live = urllib.request.urlopen(base + "/live.mp3?from=start", timeout=10)
        assert live.read1(4096)
        live.close()
        stream.peers.is_owner = lambda address: False
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(base + "/air", timeout=5)
        assert denied.value.code == 403
    finally:
        stream.stop()


def test_start_burst_covers_phrase_from_its_start(monkeypatch):
    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0)
    assert stream.start_burst_s() == rs.LIVE_BURST_S
    now = [100.0]
    monkeypatch.setattr(rs.time, "monotonic", lambda: now[0])
    stream.live_audio(tone(0.1), "start")
    now[0] += 2.0
    assert stream.start_burst_s() == pytest.approx(2.7)
    now[0] += 10.0  # фраза давно почалася: звичайний запас
    assert stream.start_burst_s() == rs.LIVE_BURST_S


def test_android_update_served_to_listeners(tmp_path):
    apk = tmp_path / "radio345.apk"
    stream = rs.RadioStream(sample_rate=SR, host="127.0.0.1", port=0, android_apk=apk)
    # Лише HTTP, без кодувальника: у CI немає ffmpeg.
    stream._server = rs._QuietServer(("127.0.0.1", 0), rs._handler_for(stream))
    threading.Thread(target=stream._server.serve_forever, daemon=True).start()
    try:
        base = "http://127.0.0.1:%d" % stream._server.server_address[1]
        with pytest.raises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(base + "/app/android", timeout=5)
        assert missing.value.code == 404
        apk.write_bytes(b"synthetic APK")
        (tmp_path / "radio345.apk.json").write_text('{"versionCode": 7, "versionName": "1.6"}')
        stream.peers.is_owner = lambda address: False
        stream.peers.is_listener = lambda address: True
        info = json.load(urllib.request.urlopen(base + "/app/android", timeout=5))
        assert info == {"versionCode": 7, "versionName": "1.6", "size": 13,
                        "sha256": hashlib.sha256(b"synthetic APK").hexdigest()}
        body = urllib.request.urlopen(base + "/app/android.apk", timeout=5)
        assert body.headers["Content-Type"] == "application/vnd.android.package-archive"
        assert body.read() == b"synthetic APK"
        stream.peers.is_listener = lambda address: False
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(base + "/app/android.apk", timeout=5)
        assert denied.value.code == 403
    finally:
        stream._server.shutdown()
        stream._server.server_close()
