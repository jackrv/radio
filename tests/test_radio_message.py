import numpy as np

from server.radio_message import RadioMessageDetector

SR = 16000


def pulses(frequency, count=3, interval=0.12):
    samples = np.zeros(SR)
    phase = np.arange(round(0.075 * SR)) * (2 * np.pi * frequency / SR)
    for pulse in range(count):
        start = round((0.19 + pulse * interval) * SR)
        samples[start:start + len(phase)] = 2500 * np.sin(phase)
    return samples.astype("<i2").tobytes()


def feed(detector, pcm, start=0):
    frame_size = 2 * SR * 30 // 1000
    notifications = 0
    for offset in range(0, len(pcm), frame_size):
        frame = pcm[offset:offset + frame_size]
        notifications += detector.feed(frame, start + (offset + len(frame)) / (2 * SR))
    return notifications


def test_repeating_radio_message_notifies_once_until_quiet():
    detector = RadioMessageDetector(SR)
    message = pulses(1510, count=4)
    assert feed(detector, message) == 1
    assert feed(detector, message, start=2) == 0
    assert feed(detector, message, start=8) == 0
    assert feed(detector, message, start=17) == 1


def test_nonmatching_patterns_and_missing_audio_do_not_notify():
    detector = RadioMessageDetector(SR)
    assert feed(detector, pulses(1000)) == 0
    assert feed(detector, pulses(1510, interval=0.20), start=1) == 0
    assert feed(detector, pulses(1510, count=1), start=2) == 0
    assert feed(detector, pulses(1510, count=2), start=3) == 0
    message = pulses(1510)
    split = round(0.302 * SR) * 2
    assert feed(detector, message[:split], start=4) == 0
    assert feed(detector, message[split:], start=4.55) == 0
