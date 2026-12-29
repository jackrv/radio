"""Читання мікшера (amixer) і зріз гулу: розбір, збереження галочки, фільтр."""
import numpy as np
import pytest

from shared import audio_choice as a
from shared import highpass, mixer

AMIXER = """Simple mixer control 'Headset',0
  Capabilities: pvolume cvolume cvolume-joined pswitch pswitch-joined cswitch cswitch-joined
  Playback channels: Front Left - Front Right
  Capture channels: Mono
  Limits: Playback 0 - 120 Capture 0 - 120
  Mono: Capture 96 [80%] [-6.00dB] [on]
  Front Left: Playback 120 [100%] [0.00dB] [on]
Simple mixer control 'PCM',0
  Capabilities: pvolume
  Playback channels: Mono
  Limits: Playback 0 - 31
  Mono: Playback 20 [65%]
"""
DEVICE = "Test USB Audio: - (hw:1,0)"


def test_parse_keeps_only_capture_controls():
    assert mixer.parse(AMIXER) == [{"name": "Headset", "index": 0, "switch": True,
                                    "min": 0, "max": 120, "value": 96, "db": -6.0}]


def test_card_comes_from_hw_or_plughw_name():
    assert mixer.card_of(DEVICE) == 1
    assert mixer.card_of("X: - (plughw:2,0)") == 2


def test_highpass_flag_survives_device_save(tmp_path):
    assert a.highpass(tmp_path) is False
    a.set_highpass(tmp_path, True)
    a.write(tmp_path, {"RADIO_INPUT_DEVICE": "", "RADIO_OUTPUT_DEVICE": ""}, a.read(tmp_path)["revision"])
    assert a.highpass(tmp_path) is True
    with pytest.raises(ValueError):
        a.set_highpass(tmp_path, "yes")


def level_db(hz, sr=16000):
    t = np.arange(sr * 2) / sr
    x = (np.sin(2 * np.pi * hz * t) * 10000).astype(np.int16)
    flt = highpass.HighPass(sr)
    # Блоками різної довжини — як віддає PortAudio на Pi.
    out = b"".join(flt.process(x[i:i + n].tobytes()) for i, n in zip(range(0, len(x), 700), [700] * 100))
    y = np.frombuffer(out, np.int16)[sr:].astype(float)
    return 20 * np.log10(np.sqrt((y ** 2).mean()) / (10000 / np.sqrt(2)))


def test_highpass_removes_mains_hum_and_keeps_speech_band():
    for hz in (50, 100, 150):
        assert level_db(hz) < -40
    for hz in (300, 1000, 3000):
        assert abs(level_db(hz)) < 0.5


def test_wrap_filters_block_before_callback():
    got = []
    cb = highpass.wrap(lambda data, n, t, s: got.append((len(data), n)), 16000)
    cb(np.zeros(480, np.int16).tobytes(), 480, None, None)
    assert got == [(960, 480)]


def test_notches_cut_the_buzz_between_speech_frequencies():
    pytest.importorskip("scipy")
    for hz in (250, 350, 450, 550):
        assert level_db(hz) < -20
    for hz in (300, 400, 1000):
        assert abs(level_db(hz)) < 0.5


def test_without_scipy_only_the_cut_below_200_works(monkeypatch):
    monkeypatch.setattr(highpass, "notch_sections", lambda *a, **k: None)
    flt = highpass.HighPass(16000)
    assert flt.sos is None and len(flt.process(np.zeros(480, np.int16).tobytes())) == 960


CM108 = """Simple mixer control 'Mic',0
  Capabilities: pvolume cvolume cswitch
  Limits: Playback 0 - 127 Capture 0 - 16
  Mono: Playback 0 [0%] [0.00dB] [off] Capture 0 [0%] [0.00dB] [on]
Simple mixer control 'Auto Gain Control',0
  Capabilities: pswitch pswitch-joined
  Playback channels: Mono
  Mono: Playback [on]
"""


def fake_alsa(calls, cards="card 2: Device [USB], device 0\n"):
    from types import SimpleNamespace

    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=cards if args[0] == "arecord" else CM108, stderr="")
    return run


def test_gain_and_agc_are_written_only_when_they_differ(monkeypatch):
    monkeypatch.setattr(mixer, "available", lambda platform=None: True)
    calls = []
    mixer.apply("USB (hw:2,0)", 100, False, fake_alsa(calls))
    assert [c[1:] for c in calls if "sset" in c] == [["-c", "2", "sset", "Mic,0", "capture", "16"],
                                                     ["-c", "2", "sset", "Auto Gain Control,0", "off"]]
    calls.clear()
    mixer.apply("USB (hw:2,0)", -1, True, fake_alsa(calls))      # -1 — підсилення не чіпати, AGC уже ввімкнено
    assert not [c for c in calls if "sset" in c]
    calls.clear()
    mixer.apply("USB (hw:2,0)", 100, False, fake_alsa(calls, cards=""))    # карту вийняли
    assert not [c for c in calls if "sset" in c]
    assert mixer.read("USB (hw:2,0)", fake_alsa([]))["agc"] is True
    assert mixer.parse_agc(AMIXER) is None


def test_panel_gain_is_saved_applied_and_reaches_the_node(tmp_path, monkeypatch):
    from server.devices import ThisMac
    from server.node_control import NodeControl
    monkeypatch.setenv("RADIO_NODE_DIR", str(tmp_path / "node"))
    applied = []
    monkeypatch.setattr(mixer, "apply", lambda device, gain, agc: applied.append((gain, agc)))
    state = ThisMac("x", tmp_path)
    state.save_mixer("mac", gain=50)
    state.save_mixer("mac", agc=True)
    assert applied == [(50, False), (50, True)]
    control = NodeControl(tmp_path / "node")
    assert (control.current("RADIO_INPUT_GAIN", -1), control.current("RADIO_INPUT_AGC", False)) == (50, True)
    with pytest.raises(ValueError):
        state.save_mixer("mac", gain=101)


def test_node_applies_gain_on_every_open(monkeypatch):
    import logging
    from types import SimpleNamespace
    from server.radio_node import mixer_setup
    seen = []
    monkeypatch.setattr(mixer, "apply", lambda *args: seen.append(args))
    values = {"RADIO_INPUT_GAIN": 100}
    apply = mixer_setup(SimpleNamespace(RADIO_INPUT_GAIN=-1, RADIO_INPUT_AGC=False),
                        SimpleNamespace(current=lambda key, default: values.get(key, default)), logging.getLogger("t"))
    apply("USB"); values["RADIO_INPUT_GAIN"] = 40; apply("USB")
    assert seen == [("USB", 100, False), ("USB", 40, False)]
    monkeypatch.setattr(mixer, "apply", lambda *args: (_ for _ in ()).throw(OSError("no")))
    apply("USB")       # невдача мікшера не зупиняє ефір
