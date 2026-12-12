import collections

import webrtcvad

from shared.diagnostics import runtime


class VADSegmenter:
    """Выделяет речевые сегменты из последовательности PCM int16 кадров."""

    def __init__(
        self,
        sample_rate: int,
        frame_ms: int,
        vad_level: int,
        preroll_ms: int,
        silence_end_ms: int,
        min_speech_ms: int,
        max_segment_s: int,
        on_discard=None,
        speech_gate=None,
        signals=None,
    ):
        self.on_discard = on_discard
        # Необов’язкова додаткова умова «кадр — мовлення» (наприклад, гучність над
        # фоном ефіру). Типово вимкнено: поведінка приймача не змінюється.
        self.speech_gate = speech_gate
        # Детектор службових сигналів рації (shared/radio_signals.py); None — вимкнено.
        # Сигнал завжди розриває фразу й стає окремим сегментом із vad["signal"].
        self.signals = signals
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self.vad_level = vad_level
        self.silence_end_ms = silence_end_ms
        self.min_speech_ms = min_speech_ms
        self.max_segment_ms = max_segment_s * 1000

        self.vad = webrtcvad.Vad(vad_level)
        self.preroll = collections.deque(
            maxlen=preroll_ms // frame_ms
        )
        self.voiced = []
        self._flags = []          # мовлення чи ні — для кожного кадру voiced
        self.silence = 0
        self.internal_pauses_ms = []
        self.speech_frames = 0
        self.in_speech = False
        self._speech_end_at = None
        self._speech_end_unix_s = None
        self._speech_source = "legacy"
        self.completed_speech_end_at = None
        self.completed_speech_end_unix_s = None
        self.completed_speech_source = "legacy"
        self.completed_vad = None
        self._recent = collections.deque(maxlen=16)   # кадри до підтвердження сигналу
        self._signal = None
        self._drain = None        # після мелодії тангенти: відкидаємо гул передачі

    def _is_speech(self, frame):
        is_speech = self.vad.is_speech(frame, self.sample_rate)
        if is_speech and self.speech_gate is not None and not self.speech_gate(frame):
            is_speech = False
        return is_speech

    def process(self, frame: bytes):
        """Принимает один аудиокадр; возвращает готовый PCM-сегмент или None."""

        if self.signals is None:
            return self._vad_step(frame, self._is_speech(frame))
        if self._signal is not None:
            return self._signal_step(frame)
        self._recent.append(frame)
        hit = self.signals.feed(frame)
        if hit is None:
            if self._drain is not None and self._draining(self.signals.last):
                return None
            return self._vad_step(frame, self._is_speech(frame))
        self._drain = None
        kind, back = hit
        back = min(back, len(self._recent))
        frames = list(self._recent)[-back:]
        # Попередні кадри сигналу вже потрапили у фразу — обрізаємо їх, фразу закриваємо.
        segment = self._cut(back - 1)
        self._recent.clear()
        self._signal = {"kind": kind, "frames": frames, "quiet": 0, "repeats": 1, "burst": True,
                        "speech": 0, "capped": False, "last": frame}
        runtime.count(f"vad.signal_{kind}")
        return segment

    def _draining(self, info):
        """Гул після мелодії: кадр відкинуто (True) чи пропуск скінчився (False)."""
        from shared import radio_signals as rs
        drain = self._drain
        drain["frames"] += 1
        if info.speechlike or drain["frames"] * self.frame_ms >= rs.MAX_SIGNAL_S * 1000:
            self._drain = None
            return False
        if info.hum:
            drain["quiet"] = 0
        else:
            drain["quiet"] += 1
            if drain["quiet"] * self.frame_ms >= rs.HUM_END_MS:
                self._drain = None
                return False
        runtime.count("vad.ptt_hum_frames_dropped")
        return True

    def _cut(self, drop):
        if not self.in_speech:
            self.preroll.clear()
            return None
        if drop:
            del self.voiced[-drop:], self._flags[-drop:]
        while self._flags and not self._flags[-1]:   # хвіст тиші перед сигналом
            self._flags.pop(); self.voiced.pop()
        self.speech_frames = sum(self._flags)
        self.silence = 0
        self.internal_pauses_ms = [p for p in self.internal_pauses_ms
                                   if p[0] < len(self.voiced) * self.frame_ms]
        return self._finish(end_reason="signal")

    def _signal_step(self, frame):
        sig = self._signal
        sig["frames"].append(frame)
        self.signals.feed(frame)
        info = self.signals.last
        from shared import radio_signals as rs
        if sig["kind"] in ("ptt", "denied"):
            # Сигнал уже весь: запис — мелодія й цей кадр, далі нова фраза.
            active, done = False, True
        else:
            active = info.alert
            if active and not sig["burst"]:
                sig["repeats"] += 1
            sig["burst"] = active
            speechy = not active and self._is_speech(frame)
            sig["speech"] = sig["speech"] + 1 if speechy else 0
            done = (not active and (sig["quiet"] + 1) * self.frame_ms >= rs.ALERT_END_MS
                    or sig["speech"] * self.frame_ms >= rs.SPEECH_BREAK_MS)
        if active:
            sig["quiet"] = 0
            sig["last"] = frame
        else:
            sig["quiet"] += 1
        capped = len(sig["frames"]) * self.frame_ms >= rs.MAX_SIGNAL_S * 1000
        if not (done or capped):
            return None
        speech_tail = sig["speech"] if done and sig["kind"] == "alert" else 0
        # Після сигналу лишаємо ~0,1 с тиші, решту відкидаємо.
        keep = len(sig["frames"]) - max(0, sig["quiet"] - 3) if done else len(sig["frames"])
        keep = min(keep, len(sig["frames"]) - speech_tail)
        frames = sig["frames"][:keep]
        segment = None
        if frames and not sig["capped"]:
            segment = b"".join(frames)
            total_ms = len(frames) * self.frame_ms
            self.completed_vad = {
                "signal": sig["kind"], "repeats": sig["repeats"], "speech_ms": 0, "total_ms": total_ms,
                "end_reason": "signal" if done else "max_duration", "speech_ratio": 0.0,
                "frame_ms": self.frame_ms, "vad_level": self.vad_level, "silence_end_ms": self.silence_end_ms,
                "min_speech_ms": self.min_speech_ms, "internal_pauses_ms": [], "trailing_silence_ms": 0,
            }
            last = sig["last"]
            self.completed_speech_end_at = getattr(last, "captured_at", None)
            self.completed_speech_end_unix_s = getattr(last, "captured_unix_s", None)
            self.completed_speech_source = getattr(last, "capture_source", "legacy")
        if not done:
            # Довга передача: віддано частину, решту до кінця сигналу лише відкидаємо.
            sig["frames"], sig["capped"] = [], True
            return segment
        tail = sig["frames"][len(sig["frames"]) - speech_tail:] if speech_tail else []
        if sig["kind"] == "ptt":
            self._drain = {"frames": 0, "quiet": 0}
        self._signal = None
        self.signals.reset()
        for item in tail:   # мовлення одразу після сигналу — початок нової фрази
            self._vad_step(item, True)
        return segment

    def _vad_step(self, frame, is_speech):
        if is_speech:
            self._speech_end_at = getattr(frame, "captured_at", None)
            self._speech_end_unix_s = getattr(frame, "captured_unix_s", None)
            self._speech_source = getattr(frame, "capture_source", "legacy")

        if not self.in_speech:
            self.preroll.append(frame)

            if is_speech:
                self.in_speech = True
                self.voiced = list(self.preroll)
                self._flags = [False] * (len(self.voiced) - 1) + [True]
                self.silence = 0
                self.speech_frames = 1

            return None

        self.voiced.append(frame)
        self._flags.append(bool(is_speech))
        if is_speech:
            if self.silence:
                # Початок паузи відносно WAV, включно з преролом.
                start_frame = len(self.voiced) - 1 - self.silence
                self.internal_pauses_ms.append([start_frame * self.frame_ms, self.silence * self.frame_ms])
            self.silence = 0
            self.speech_frames += 1
        else:
            self.silence += 1

        total_ms = len(self.voiced) * self.frame_ms

        if (
            self.silence * self.frame_ms >= self.silence_end_ms
            or total_ms >= self.max_segment_ms
        ):
            return self._finish("max_duration" if total_ms >= self.max_segment_ms else "silence")

        return None

    def _finish(self, end_reason):
        total_ms = len(self.voiced) * self.frame_ms
        speech_ms = self.speech_frames * self.frame_ms
        segment = None

        if speech_ms >= self.min_speech_ms:
            segment = b"".join(self.voiced)
            self.completed_vad = {
                "speech_ms": speech_ms,
                "total_ms": total_ms,
                "end_reason": end_reason,
                "speech_ratio": speech_ms / total_ms,
                "frame_ms": self.frame_ms,
                "vad_level": self.vad_level,
                "silence_end_ms": self.silence_end_ms,
                "min_speech_ms": self.min_speech_ms,
                "internal_pauses_ms": self.internal_pauses_ms,
                "trailing_silence_ms": self.silence * self.frame_ms,
            }
            self.completed_speech_end_at = self._speech_end_at
            self.completed_speech_end_unix_s = self._speech_end_unix_s
            self.completed_speech_source = self._speech_source
        elif self.voiced:
            # Видно, скільки коротких фрагментів відсіяно порогом MIN_SPEECH_MS.
            if self.on_discard is not None:
                self.on_discard(b"".join(self.voiced), self.sample_rate, speech_ms)
            runtime.count("vad.short_discarded")
            runtime.observe("vad.short_discarded_speech", speech_ms / 1000)

        self.in_speech = False
        self.voiced = []
        self._flags = []
        self.silence = 0
        self.internal_pauses_ms = []
        self.speech_frames = 0
        self.preroll.clear()
        self._speech_end_at = None
        self._speech_end_unix_s = None
        self._speech_source = "legacy"

        return segment
