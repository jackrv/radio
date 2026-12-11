"""Донавчена Whisper tiny на Pi (faster-whisper, CPU INT8) з інтерфейсом WhisperRecognizer.

Підказка — лише коди доби запису, як у навчанні tiny v2; повна підказка Mac (словники, фрази)
цій моделі не допомагає. Зациклений сегмент обрізається до першої копії повтору, а не
відкидається цілим: tiny зациклюється на незнайомому слові після правильного початку.
"""
import re
import time
import zlib

from shared import daily_codes
from shared.diagnostics import runtime
from shared.whisper_result import COMPRESSION_LIMIT, extract_text

_WORD = re.compile(r"[\w’'ʼ`]+")
_CLAUSE_END = re.compile(r"[,.;!?]")
REPETITION_PENALTY = 1.2


def compression_ratio(text):
    raw = text.encode()
    return len(raw) / len(zlib.compress(raw)) if raw else 0.0


def trim_loop(text, min_repeats=3, max_unit=10):
    """Текст до кінця першої копії шматка (1–max_unit слів), повтореного поспіль ≥ min_repeats разів.

    Подвоєння («Вишня 0 42, Вишня 0 42», «24 24») — звичайна форма виклику, тому повтор від трьох.
    """
    words = [(m.group().casefold(), m.end()) for m in _WORD.finditer(text)]
    keys = [w for w, _ in words]
    for start in range(len(keys)):
        for size in range(1, max_unit + 1):
            unit = keys[start:start + size]
            if len(unit) < size:
                break
            copies = 1
            while keys[start + copies * size:start + (copies + 1) * size] == unit:
                copies += 1
            if copies >= min_repeats:
                # Повтор може початися посеред групи («…, Граб | 24 24, Граб | 24 24…»): дотягуємо
                # обрізання до найближчої коми чи крапки, але не далі кінця другої копії.
                cut, limit = words[start + size - 1][1], words[start + 2 * size - 1][1]
                stop = _CLAUSE_END.search(text, cut, limit)
                return text[:stop.start() if stop else cut]
    return text


def tiny_model(config):
    """Папка донавченої tiny, якщо модель на місці; інакше None."""
    path = getattr(config, "TINY_MODEL_DIR", None)
    return path if path is not None and (path / "model.bin").is_file() else None


def model_label(path):
    """Назва моделі для архіву й панелі: «whisper-tiny:v5» з файла VERSION поруч із моделлю."""
    try:
        version = (path / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        version = ""
    return f"{path.name}:{version}" if version else path.name


def whisper_model(config):
    """Назва моделі розпізнавання для панелі; None — моделі немає."""
    tiny = tiny_model(config)
    return model_label(tiny) if tiny is not None else None


def day_codes_prompt(db_path, at):
    """Коди доби моменту at через кому (без постійних); None, якщо кодів немає."""
    from contextlib import closing
    import json
    from shared.sqlite_connection import read_only
    with closing(read_only(db_path, timeout=0.5)) as db:
        row = db.execute("SELECT codes FROM daily_codes WHERE day=?", (daily_codes.local_day(at),)).fetchone()
    codes = [c for c in (json.loads(row[0]) if row else []) if isinstance(c, str)]
    return ", ".join(codes) or None


class TinyRecognizer:
    """transcribe(audio, prompt=None) → {"text", "segments"} як у mlx_whisper; prompt="" — без підказки."""

    def __init__(self, model_path, language, sample_rate, prompt, log, db_path=None, threads=2,
                 repetition_penalty=REPETITION_PENALTY, clock=time.time, codes_ttl=30.0):
        self.model_path = str(model_path)
        self.language = language
        self.sample_rate = sample_rate
        self.prompt = prompt          # повна підказка словника; tiny її не використовує (лише для сумісності)
        self.log = log
        self.db_path = db_path
        self.threads = threads
        self.repetition_penalty = repetition_penalty
        self.clock = clock            # момент запису для вибору доби кодів
        self.codes_ttl = codes_ttl
        self._codes = {}              # доба → (monotonic, prompt)
        self._model = None
        self.on_state = None          # (sending | ready) — для схеми панелі

    def _state(self, state):
        if self.on_state is None:
            return
        try:
            self.on_state(state)
        except Exception:
            runtime.count("whisper_state.error")   # показ стану не заважає розпізнаванню

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            runtime.gauge("models.whisper", "loading")
            self._model = WhisperModel(self.model_path, device="cpu", compute_type="int8", cpu_threads=self.threads)
            runtime.gauge("models.whisper", "ready")
        return self._model

    def warmup(self):
        import numpy as np
        self.log.info("Завантажую Whisper tiny (%s)...", self.model_path)
        with runtime.timed("asr.whisper_warmup"):
            self.transcribe(np.zeros(self.sample_rate, dtype=np.float32), prompt="")

    def unload(self):
        self._model = None
        runtime.gauge("models.whisper", "unloaded")

    def codes_prompt(self):
        if self.db_path is None:
            return None
        at = self.clock()
        day = daily_codes.local_day(at)
        cached = self._codes.get(day)
        if cached is None or time.monotonic() - cached[0] >= self.codes_ttl:
            try:
                value = day_codes_prompt(self.db_path, at)
            except Exception as exc:
                self.log.warning("Коди доби для підказки tiny не прочитано: %s", type(exc).__name__)
                value = cached[1] if cached else None
            cached = self._codes[day] = (time.monotonic(), value)
        return cached[1]

    def transcribe(self, audio, prompt=None):
        initial = None if prompt == "" else self.codes_prompt()
        self._state("sending")
        try:
            segments, _ = self._load().transcribe(
                audio, language=self.language, temperature=0.0, condition_on_previous_text=False,
                vad_filter=False, initial_prompt=initial, repetition_penalty=self.repetition_penalty)
            segments = list(segments)   # генератор: розпізнавання йде тут
        finally:
            self._state("ready")
        parts = []
        for s in segments:
            part = {"start": s.start, "end": s.end, "text": s.text, "avg_logprob": s.avg_logprob,
                    "no_speech_prob": s.no_speech_prob, "compression_ratio": s.compression_ratio,
                    "temperature": s.temperature}
            if s.compression_ratio > COMPRESSION_LIMIT:
                trimmed = trim_loop(s.text)
                if trimmed != s.text:
                    runtime.count("asr.tiny_loop_trimmed")
                    part.update(text=trimmed, compression_ratio=compression_ratio(trimmed), looped_text=s.text)
            parts.append(part)
        return {"text": " ".join(p["text"].strip() for p in parts).strip(), "segments": parts,
                "language": self.language, "prompted": bool(initial)}

    extract_text = staticmethod(extract_text)
