"""Службові сигнали рації на лінійному вході: їх не треба розпізнавати Whisper.

- ``ptt`` — натискання тангенти: мелодія ~160 мс із чотирьох нот по ~40 мс —
  787, 525, 787, 650 Гц (у кожної сильна друга гармоніка). Мелодія завжди та сама й
  не залежить від того, скільки тримали тангенту; сама вона й розрізає фрази.
- ``denied`` — відмова в передачі: рівний тон 600 Гц ~0,5 с без гармонік.
- ``alert`` — нове повідомлення на рації: ~0,5 с тонів 1500/2000 Гц, що чергуються
  по 60 мс; повторюється кожні ~1,5 с, доки його не скасують на рації.

Ознаки — лише числа (частоти, тривалість, частки енергії); записів ефіру в коді немає.
Заміри: docs/reports/2026-12-10-radio-signals.md.
"""

import collections
import re

import numpy as np

KINDS = ("ptt", "alert", "denied")

TONE_MIN_RMS = 0.03        # сигнали рації: ~0,28 на AB17X, ~0,08 на USB PnP (02.01); тихіше — не наші
TONE_SHARE = 0.6           # частка енергії (>200 Гц) у трьох найсильніших піках
ALERT_HZ = (1500, 2000)
ALERT_TOL_HZ = 90
ALERT_START_FRAMES = 6     # ~180 мс поспіль
ALERT_END_MS = 3000        # без нового повтору стільки — серію закінчено
SPEECH_BREAK_MS = 300      # мовлення під час серії повідомлення — серію закрито
MAX_SIGNAL_S = 180
DENIED_HZ = 600
DENIED_TOL_HZ = 40
DENIED_FRAMES = (12, 23)   # ~0,36–0,7 с поспіль; довший тон — не відмова

# Після мелодії, доки тримають тангенту, рація дає імпульси кожні 60 мс (слоти DMR):
# VAD бачить у них мовлення, тож нарізка їх відкидає (shared/vad.py).
HUM_MIN_RMS = 0.004        # імпульси ~0,008–0,011; тиша лінії ~0,001
HUM_LOW_SHARE = 0.8        # частка енергії нижче 200 Гц
HUM_END_MS = 300           # без імпульсів стільки — передачу закінчено (у них бувають паузи ~150 мс)
SPEECH_MIN_RMS = 0.02      # гучне й не низькочастотне — уже мовлення, а не гул
SPEECH_LOW_SHARE = 0.5

# Мелодія тангенти: ноти з кроком 10 мс; символ ноти — за енергією основного тону й
# другої гармоніки (±60 Гц), «?» — гучне, але не нота, «.» — тихо.
MELODY_STEP_MS = 10
MELODY_NOTES = {"a": 787, "b": 525, "c": 650}
MELODY_NOTE_TOL_HZ = 60
MELODY_MIN_RMS = 0.03      # мелодія ~0,28 (AB17X) чи ~0,08 (USB PnP); решту відсіює послідовність нот
MELODY_NOTE_SHARE = 0.5
MELODY = re.compile(r"a{2,6}.{0,2}?b{2,6}.{0,2}?a{2,6}.{0,2}?c{2,6}")
MELODY_HISTORY = 40        # кроків (400 мс) — мелодія ~16


class Frame:
    __slots__ = ("rms", "tonal", "alert", "denied", "hum", "speechlike")


def analyze(frame, sample_rate):
    raw = np.frombuffer(frame, dtype=np.int16).astype(np.float32) / 32768.0
    out = Frame()
    out.tonal = out.alert = out.denied = out.hum = out.speechlike = False
    if raw.size < 64:
        out.rms = 0.0
        return out
    x = raw - raw.mean()
    out.rms = float(np.sqrt(np.mean(x * x)))
    if out.rms < HUM_MIN_RMS:
        return out
    size = 1024 if x.size <= 1024 else 1 << (x.size - 1).bit_length()
    power = np.abs(np.fft.rfft(x * np.hanning(x.size), size)) ** 2
    freqs = np.fft.rfftfreq(size, 1 / sample_rate)
    low = float(power[freqs <= 200].sum()) / (float(power.sum()) or 1e-12)
    out.hum = low >= HUM_LOW_SHARE
    out.speechlike = out.rms >= SPEECH_MIN_RMS and low < SPEECH_LOW_SHARE
    if out.rms < TONE_MIN_RMS:
        return out
    high = power[freqs > 200]
    high_total = float(high.sum()) or 1e-12
    # Три піки з околицею ±2 біни (вікно Ганна розмазує тон на кілька бінів).
    work, peaks, energy = high.copy(), [], 0.0
    hf = freqs[freqs > 200]
    for _ in range(3):
        k = int(np.argmax(work))
        lo, hi = max(0, k - 2), k + 3
        energy += float(work[lo:hi].sum())
        work[lo:hi] = 0
        peaks.append(float(hf[k]))
    out.tonal = energy / high_total >= TONE_SHARE
    if not out.tonal:
        return out
    main = peaks[0]
    # Основний тон чи гармоніка (3000 = 2×1500).
    out.alert = any(abs(main - f) <= ALERT_TOL_HZ or abs(main - 2 * f) <= 2 * ALERT_TOL_HZ for f in ALERT_HZ) \
        and any(abs(p - f) <= ALERT_TOL_HZ for p in peaks for f in ALERT_HZ)
    out.denied = not out.alert and abs(main - DENIED_HZ) <= DENIED_TOL_HZ
    return out


class MelodyNotes:
    """Кадр → символи нот із кроком MELODY_STEP_MS."""

    def __init__(self, sample_rate):
        self.step = sample_rate * MELODY_STEP_MS // 1000
        self.size = 4 * self.step
        self.window = np.hanning(self.step)
        freqs = np.fft.rfftfreq(self.size, 1 / sample_rate)
        self.masks = {name: (np.abs(freqs - hz) <= MELODY_NOTE_TOL_HZ) | (np.abs(freqs - 2 * hz) <= MELODY_NOTE_TOL_HZ)
                      for name, hz in MELODY_NOTES.items()}

    def __call__(self, frame):
        x = np.frombuffer(frame, dtype=np.int16).astype(np.float32) / 32768.0
        out = []
        for i in range(0, x.size - self.step + 1, self.step):
            s = x[i:i + self.step]
            s = s - s.mean()
            if float(np.sqrt(np.mean(s * s))) < MELODY_MIN_RMS:
                out.append(".")
                continue
            power = np.abs(np.fft.rfft(s * self.window, self.size)) ** 2
            total = float(power.sum()) or 1e-12
            shares = {name: float(power[mask].sum()) / total for name, mask in self.masks.items()}
            name = max(shares, key=shares.get)
            out.append(name if shares[name] >= MELODY_NOTE_SHARE else "?")
        return out


class SignalDetector:
    """Покадровий детектор сигналу. ``feed`` → None або (kind, скільки кадрів назад він почався, включно з поточним)."""

    def __init__(self, sample_rate):
        self.sample_rate = sample_rate
        self.notes = MelodyNotes(sample_rate)
        self.alert_run = 0
        self.denied_run = 0
        self.frame_no = 0
        self.history = collections.deque(maxlen=MELODY_HISTORY)   # (символ, № кадру)
        self.last = None

    def reset(self):
        self.alert_run = self.denied_run = 0
        self.history.clear()

    def feed(self, frame):
        # Зі зрізом гулу кадр несе й звук до фільтра (shared/highpass.Filtered).
        source = getattr(frame, "unfiltered", None) or frame
        info = self.last = analyze(source, self.sample_rate)
        self.frame_no += 1
        self.alert_run = self.alert_run + 1 if info.alert else 0
        if self.alert_run == ALERT_START_FRAMES:
            self.history.clear()
            return "alert", ALERT_START_FRAMES
        # Відмова: рівний тон скінчився й тривав, скільки треба.
        if info.denied:
            self.denied_run += 1
        else:
            run, self.denied_run = self.denied_run, 0
            if DENIED_FRAMES[0] <= run <= DENIED_FRAMES[1]:
                self.history.clear()
                return "denied", run + 1
        self.history.extend((note, self.frame_no) for note in self.notes(source))
        text = "".join(note for note, _ in self.history)
        # Мелодія скінчилася: після останньої ноти вже є інший символ.
        match = MELODY.search(text)
        if match is None or match.end() >= len(text):
            return None
        start = self.history[match.start()][1]
        self.history.clear()
        return "ptt", self.frame_no - start + 1
