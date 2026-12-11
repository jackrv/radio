"""Службові сигнали рації на лінійному вході: їх не треба розпізнавати Whisper.

- ``ptt`` — власна передача: коротка мелодія ~170 мс (тони 450–1700 Гц), далі
  низькочастотні імпульси кожні 60 мс, доки натиснуто тангенту.
- ``alert`` — нове повідомлення на рації: ~0,5 с тонів 1500/2000 Гц, що чергуються
  по 60 мс; повторюється кожні ~1,5 с, доки його не скасують на рації.

Ознаки — лише числа (частоти, тривалість, частки енергії); записів ефіру в коді немає.
Заміри: docs/reports/2026-12-10-radio-signals.md.
"""

import numpy as np

KINDS = ("ptt", "alert")

TONE_MIN_RMS = 0.05        # сигнали гучні (~0,28); тихі тональні кадри — не наші
TONE_SHARE = 0.6           # частка енергії (>200 Гц) у трьох найсильніших піках
ALERT_HZ = (1500, 2000)
ALERT_TOL_HZ = 90
ALERT_START_FRAMES = 6     # ~180 мс поспіль
PTT_BAND_HZ = (400, 1750)
PTT_START_FRAMES = 4       # ~120 мс мелодії
PTT_MAX_FRAMES = 9         # мелодія коротша за ~270 мс; довший тон — не тангента
PTT_HUM_FRAMES = 3         # після мелодії гул щонайменше в 3 кадрах…
PTT_HUM_WAIT_FRAMES = 10   # …із перших 10 (~300 мс)
HUM_MIN_RMS = 0.004        # гул передачі ~0,008–0,011; тиша лінії ~0,001
HUM_LOW_SHARE = 0.8        # частка енергії нижче 200 Гц
PTT_END_MS = 300           # без гулу стільки — передачу закінчено
ALERT_END_MS = 3000        # без нового повтору стільки — серію закінчено
SPEECH_BREAK_MS = 300      # мовлення під час серії повідомлення — серію закрито
MAX_SIGNAL_S = 180


class Frame:
    __slots__ = ("rms", "tonal", "alert", "ptt_tone", "hum")


def analyze(frame, sample_rate):
    raw = np.frombuffer(frame, dtype=np.int16).astype(np.float32) / 32768.0
    out = Frame()
    out.tonal = out.alert = out.ptt_tone = out.hum = False
    if raw.size < 64:
        out.rms = 0.0
        return out
    x = raw - raw.mean()
    out.rms = float(np.sqrt(np.mean(x * x)))
    size = 1024 if x.size <= 1024 else 1 << (x.size - 1).bit_length()
    power = np.abs(np.fft.rfft(x * np.hanning(x.size), size)) ** 2
    freqs = np.fft.rfftfreq(size, 1 / sample_rate)
    total = float(power.sum()) or 1e-12
    high = power[freqs > 200]
    high_total = float(high.sum()) or 1e-12
    # «Гул» — імпульси кожні 60 мс (слоти DMR), тож кадр 30 мс ловить їх через раз:
    # кінець передачі рахуємо за PTT_END_MS без жодного імпульсу.
    out.hum = out.rms >= HUM_MIN_RMS and float(power[freqs <= 200].sum()) / total >= HUM_LOW_SHARE
    if out.rms < TONE_MIN_RMS:
        return out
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
    out.ptt_tone = not out.alert and PTT_BAND_HZ[0] <= main <= PTT_BAND_HZ[1]
    return out


class SignalDetector:
    """Покадровий детектор початку сигналу. ``feed`` → None або (kind, кадрів сигналу вже минуло)."""

    def __init__(self, sample_rate):
        self.sample_rate = sample_rate
        self.alert_run = 0
        self.ptt_run = 0
        self.pending = None       # мелодія скінчилася — чекаємо гулу: [кадрів мелодії, кадрів після, з гулом]
        self.last = None

    def reset(self):
        self.alert_run = self.ptt_run = 0
        self.pending = None

    def feed(self, frame):
        # Зі зрізом гулу кадр несе й звук до фільтра: без нього тангенту не видно.
        info = self.last = analyze(getattr(frame, "unfiltered", None) or frame, self.sample_rate)
        self.alert_run = self.alert_run + 1 if info.alert else 0
        if self.alert_run == ALERT_START_FRAMES:
            self.ptt_run, self.pending = 0, None
            return "alert", ALERT_START_FRAMES
        if self.pending is not None:
            self.pending[1] += 1
            self.pending[2] += info.hum
            run, seen, hum = self.pending
            if hum >= PTT_HUM_FRAMES:
                self.pending = None
                return "ptt", run + seen
            if seen >= PTT_HUM_WAIT_FRAMES:
                self.pending = None
        if info.ptt_tone or (info.tonal and self.ptt_run and not info.alert):
            self.ptt_run = min(self.ptt_run + 1, PTT_MAX_FRAMES + 1)   # довгий тон — не мелодія тангенти
            return None
        run, self.ptt_run = self.ptt_run, 0
        # Мелодію схожі голосні дають часто (925 разів на 520 фразах), а гул після неї — ні.
        if PTT_START_FRAMES <= run <= PTT_MAX_FRAMES and not info.tonal and self.pending is None:
            self.pending = [run, 1, int(info.hum)]
        return None
