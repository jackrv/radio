"""Виявлення трьох імпульсів вхідного повідомлення у PCM радіовузла."""

from collections import deque

import numpy as np


class RadioMessageDetector:
    REPEAT_GAP_S = 8.0

    def __init__(self, sample_rate):
        self.sample_rate = sample_rate
        self.window_size = round(sample_rate * 0.032)
        self.hop = round(sample_rate * 0.010)
        self.fft_size = 4 * self.window_size
        self.window = np.hanning(self.window_size)
        freq = np.fft.rfftfreq(self.fft_size, 1 / sample_rate)
        self.band = (freq >= 1450) & (freq <= 1570)
        self.audio_band = (freq >= 100) & (freq <= 4000)
        self.center = (freq >= 1480) & (freq <= 1550)
        self.buffer = b""
        self.frame_end = None
        self.window_index = 0
        self.burst_start = None
        self.bursts = deque(maxlen=3)
        self.last_match = float("-inf")

    def feed(self, pcm, end):
        """Повертає True на першій повній групі. end — монотонний час кінця PCM."""
        duration = len(pcm) / (2 * self.sample_rate)
        if self.frame_end is not None and abs(end - duration - self.frame_end) > 0.065:
            self.buffer = b""
            self.burst_start = None
            self.bursts.clear()
        self.frame_end = end
        self.buffer += pcm
        samples = np.frombuffer(self.buffer, dtype="<i2")
        if len(samples) < self.window_size:
            return False
        windows = np.lib.stride_tricks.sliding_window_view(samples, self.window_size)[::self.hop]
        frames = windows.astype(np.float64) / 32768
        frames -= frames.mean(axis=1, keepdims=True)
        power = np.abs(np.fft.rfft(frames * self.window, n=self.fft_size, axis=1)) ** 2
        matches = (
            ((frames ** 2).mean(axis=1) > 10 ** (-48 / 10))
            & (power[:, self.band].sum(axis=1) >= 0.76 * power[:, self.audio_band].sum(axis=1))
            & self.center[np.argmax(power, axis=1)]
        )
        notify = False
        for match in matches:
            index = self.window_index
            self.window_index += 1
            if match:
                if self.burst_start is None:
                    self.burst_start = index
                continue
            if self.burst_start is None:
                continue
            start = self.burst_start
            self.burst_start = None
            if not 4 <= index - start <= 12:
                self.bursts.clear()
                continue
            self.bursts.append(start)
            if len(self.bursts) == 3:
                a, b, c = self.bursts
                if 9 <= b - a <= 15 and 9 <= c - b <= 15:
                    notify |= end - self.last_match >= self.REPEAT_GAP_S
                    self.last_match = end
        self.buffer = self.buffer[2 * len(windows) * self.hop:]
        return notify
