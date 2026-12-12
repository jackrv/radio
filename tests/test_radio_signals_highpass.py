"""Зі зрізом гулу детектор бачить звук до фільтра; мелодію тангенти фільтр не ламає."""
from types import SimpleNamespace

import pytest

pytest.importorskip("scipy")

from shared.highpass import wrap
from shared.radio_signals import SignalDetector
from shared.vad import VADSegmenter
from tests.test_radio_signals import FRAME, melody, pcm, silence, voice


def run(audio, unfiltered):
    seg = VADSegmenter(16000, 30, 2, 500, 600, 500, 20, signals=SignalDetector(16000))
    found = []

    def callback(block, *_):
        if not unfiltered:
            block = bytes(block)   # як було: детектор бачить лише відфільтроване
        result = seg.process(block)
        if result is not None:
            found.append(seg.completed_vad.get("signal"))

    on_audio = wrap(callback, 16000)
    audio += b"\0" * (16000 * 2 * 5)
    for i in range(0, len(audio) - 2 * FRAME + 1, 2 * FRAME):
        on_audio(audio[i:i + 2 * FRAME], FRAME, SimpleNamespace(), None)
    return found


def test_ptt_melody_is_found_with_highpass():
    audio = pcm(silence(0.5), voice(1.5), silence(0.2), melody(), silence(0.2), voice(1.5))
    for unfiltered in (False, True):
        assert run(audio, unfiltered=unfiltered) == [None, "ptt", None]


def test_highpass_block_keeps_unfiltered_copy():
    captured = []
    on_audio = wrap(lambda block, *_: captured.append(block), 16000)
    raw = pcm(melody())[:2 * FRAME]
    on_audio(raw, FRAME, SimpleNamespace(), None)
    assert captured[0].unfiltered == raw and bytes(captured[0]) != raw
