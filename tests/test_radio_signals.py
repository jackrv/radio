"""Службові сигнали рації: синтетичні тони за замірами (docs/reports/2026-12-10-radio-signals.md)."""
from unittest.mock import Mock

import numpy as np
import pytest

from server.segment_timing import SegmentTiming, TimedSegment
from shared.radio_signals import SignalDetector
from shared.runtime_settings import validate
from shared.vad import VADSegmenter

SR = 16000
FRAME = SR * 30 // 1000


def tone(hz, seconds, amp=0.4):
    t = np.arange(int(SR * seconds)) / SR
    return amp * np.sin(2 * np.pi * hz * t)


def silence(seconds):
    return np.zeros(int(SR * seconds))


def alert_burst():
    return np.concatenate([tone(hz, 0.06) for _ in range(4) for hz in (1500, 2000)])


def note(hz, seconds=0.04):
    """Нота мелодії тангенти: основний тон і сильніша друга гармоніка."""
    return tone(hz, seconds, 0.15) + tone(2 * hz, seconds, 0.25)


def melody():
    return np.concatenate([note(hz) for hz in (787, 525, 787, 650)])


def ptt(hold_s):
    pulses = silence(hold_s)
    for start in range(0, len(pulses) - 160, int(SR * 0.06)):   # імпульс кожні 60 мс
        pulses[start:start + 160] = -0.02
    return np.concatenate([melody(), pulses])


def voice(seconds):
    """Схоже на голосне мовлення для webrtcvad: гармоніки 140 Гц зі змінною обвідною."""
    t = np.arange(int(SR * seconds)) / SR
    wave = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 25))
    return 0.15 * wave * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t)) + 0.01 * np.random.default_rng(1).standard_normal(t.size)


def pcm(*parts):
    return (np.clip(np.concatenate(parts), -1, 1) * 32767).astype(np.int16).tobytes()


def segments(audio, signals=True):
    seg = VADSegmenter(SR, 30, 2, 500, 600, 500, 20, signals=SignalDetector(SR) if signals else None)
    out = []
    audio += b"\0" * (SR * 2 * 5)
    for i in range(0, len(audio) - 2 * FRAME + 1, 2 * FRAME):
        result = seg.process(audio[i:i + 2 * FRAME])
        if result is not None:
            out.append((len(result) / (2 * SR), dict(seg.completed_vad)))
    return out


def test_alert_repeats_make_one_segment():
    audio = pcm(silence(0.5), *[np.concatenate([alert_burst(), silence(1.0)]) for _ in range(3)])
    found = segments(audio)
    assert [(vad["signal"], vad["repeats"]) for _, vad in found] == [("alert", 3)]


def test_ptt_melody_cuts_phrases_before_and_after():
    # Паузи коротші за SILENCE_END_MS: без мелодії це була б одна фраза.
    audio = pcm(silence(0.5), voice(1.5), silence(0.2), melody(), silence(0.2), voice(1.5))
    found = segments(audio)
    assert [vad.get("signal") for _, vad in found] == [None, "ptt", None]
    before, ptt_seg, after = found
    assert before[0] < 2.2 and ptt_seg[0] <= 0.4 and after[0] < 2.7
    assert len(segments(audio, signals=False)) == 1


def test_ptt_is_only_the_melody_whatever_the_hold():
    for hold in (0.0, 2.0):
        found = segments(pcm(silence(0.5), melody(), silence(hold + 1.0)))
        assert [(vad.get("signal"), round(length, 1) <= 0.4) for length, vad in found] == [("ptt", True)]


def test_speech_during_alert_series_closes_it():
    audio = pcm(silence(0.5), alert_burst(), silence(0.8), voice(1.5))
    found = segments(audio)
    assert [vad.get("signal") for _, vad in found] == ["alert", None]


def test_without_detector_nothing_changes():
    audio = pcm(silence(0.5), voice(1.5), silence(0.3), ptt(2.0))
    assert all("signal" not in vad for _, vad in segments(audio, signals=False))


def test_steady_tone_is_not_a_ptt_melody():
    assert all(vad.get("signal") is None for _, vad in segments(pcm(silence(0.5), tone(800, 1.0), silence(1.0))))


def test_denied_tone_cuts_phrases_and_is_its_own_record():
    audio = pcm(silence(0.5), voice(1.5), silence(0.2), tone(600, 0.5), silence(0.2), voice(1.5))
    assert [vad.get("signal") for _, vad in segments(audio)] == [None, "denied", None]


def test_long_600_hz_tone_is_not_a_denial():
    assert all(vad.get("signal") is None for _, vad in segments(pcm(silence(0.5), tone(600, 1.2), silence(1.0))))


def make_worker(texts):
    from server.transcriber import Transcriber
    recognizer, processor = Mock(), Mock()
    worker = Transcriber(segments=Mock(), recognizer=recognizer, process_text=Mock(), event_processor=processor,
                         sample_rate=SR, min_rms=0.02, normalize_audio=True, debug_rms=False, blacklist=(), log=Mock())
    worker.signal_texts = texts
    return worker, recognizer, processor


def signal_segment(kind):
    segment = TimedSegment(pcm(silence(1.0)), SegmentTiming(enqueued_at=0.0, enqueued_unix_s=0.0))
    segment.vad = {"signal": kind, "repeats": 1}
    return segment


def test_signal_skips_whisper_and_uses_settings_text():
    worker, recognizer, processor = make_worker({"ptt": "Синтетик 1", "alert": "Повідомлення"})
    segment = signal_segment("ptt")
    worker.process_segment(segment)
    recognizer.transcribe.assert_not_called()
    worker.process_text.assert_not_called()
    processor.process.assert_called_once_with("Синтетик 1", segment, raw_text="Синтетик 1", signal="ptt")


def test_empty_signal_text_means_archive_only():
    worker, recognizer, processor = make_worker({"ptt": "", "alert": ""})
    worker.process_segment(signal_segment("alert"))
    recognizer.transcribe.assert_not_called()
    processor.process.assert_not_called()


def test_signal_text_setting_is_one_short_line():
    assert validate({"SIGNAL_PTT_TEXT": "  Синтетик   1 "}) == {"SIGNAL_PTT_TEXT": "Синтетик 1"}
    for bad in ("a\nb", "x" * 61, 5):
        with pytest.raises(ValueError):
            validate({"SIGNAL_ALERT_TEXT": bad})


def test_hum_while_holding_ptt_is_dropped():
    assert [vad.get("signal") for _, vad in segments(pcm(silence(0.5), ptt(3.0), silence(1.0)))] == ["ptt"]
    assert len(segments(pcm(silence(0.5), ptt(3.0), silence(1.0)), signals=False)) >= 1   # без детектора гул — «фраза»


def test_reply_after_ptt_hum_is_kept():
    found = segments(pcm(silence(0.5), ptt(2.0), silence(0.4), voice(1.5)))
    assert [vad.get("signal") for _, vad in found] == ["ptt", None]
    assert found[1][0] >= 1.5


def test_quiet_card_melody_is_found():
    # USB PnP (02.01) дає мелодію ~0,08 замість ~0,28: ноти ті самі, рівень нижчий.
    audio = pcm(silence(0.5), voice(1.5) * 0.3, silence(0.2), melody() * 0.28, silence(1.0))
    assert [vad.get("signal") for _, vad in segments(audio)][-1] == "ptt"
