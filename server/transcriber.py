import os
import re
import sqlite3
import time
import threading
from server.audio_debug import save_debug_audio
from shared.audio import prepare_audio
from shared.analyzer import is_low_confidence_short, looks_like_garbage, strip_dictionary_echo
from shared.callsigns import normalize
from shared.diagnostics import runtime
from shared.whisper_result import RecognizerUnavailable, is_looped


class Transcriber:
    """Обрабатывает аудиосегменты и передаёт события в EventProcessor."""

    def __init__(
        self,
        segments,
        recognizer,
        process_text,
        event_processor,
        sample_rate,
        min_rms,
        normalize_audio,
        debug_rms,
        blacklist,
        log,
        health=None,
        text_lists=None,
        recorder=None,
        abandon_event=None,
    ):
        self.abandon_event = abandon_event or threading.Event()
        self.recorder = recorder
        self.segments = segments
        # Стан прогресу для супервізора; None — без контролю (тести, старий код).
        self.health = health
        # Живі списки з SQLite (фрази-галюцинації, алиаси); None — статичний blacklist.
        self.text_lists = text_lists
        # Інші живі джерела (словники, налаштування обробки): викликаються перед сегментом.
        self.refreshers = ()
        self.garbage_limits = {}
        # {"max_words": .., "logprob": ..} — відкидати короткий текст із низькою
        # впевненістю Whisper; None — правило вимкнене (задає фабрика приймача).
        self.low_confidence = None
        # Другий шанс: якщо з підказкою Whisper зациклився й тексту не лишилося — ще раз без
        # підказки (назви словника в підказці провокують такі петлі). Вмикає фабрика з config.
        self.retry_without_prompt = False
        # Пороги мовчазного відсіву шматків Whisper і переліку назв (docs/filters.md); None — типові з коду.
        self.segment_limits = None
        self.echo_min_run = 3
        self._whisper_called = False
        self._whisper_failed = False
        self._unavailable = False
        self.recognizer = recognizer
        self.process_text = process_text
        self.event_processor = event_processor
        self.sample_rate = sample_rate
        self.min_rms = min_rms
        self.normalize_audio = normalize_audio
        self.debug_rms = debug_rms
        self.debug_audio = os.getenv("RADIO_DEBUG_AUDIO") == "1"
        self.debug_audio_count = 0
        self.blacklist = {
            self._blacklist_key(item)
            for item in blacklist
            if item
        }
        self.log = log
        # Накопичене: next_deferred() → (id, pcm) чи None, finish_deferred(id, trace); None — вимкнено.
        self.deferred = None
        self._dry = False          # доробка накопиченого: без подій і Telegram
        self._deferred_idle_until = 0.0   # накопиченого немає — не питати архів щосекунди
        self.daily_code_formatter = None
        # Текст службових сигналів рації ({"ptt": .., "alert": ..}); задає фабрика з налаштувань.
        self.signal_texts = None

    @staticmethod
    def _blacklist_key(value: str) -> str:
        """Нормализует текст для сравнения целых фраз."""
        words = re.findall(
            r"[^\W_]+",
            normalize(value),
            flags=re.UNICODE,
        )
        return " ".join(words)

    def _is_blacklisted(self, text: str) -> bool:
        """Фраза з чорного списку цілком — або кілька її повторів («Дякую за перегляд! Дякую…»)."""
        keys = self.text_lists.blacklist if self.text_lists is not None else self.blacklist
        key = self._blacklist_key(text)
        if key and key in keys:
            return True
        parts = [k for k in (self._blacklist_key(p) for p in re.split(r"[.!?;…]+", text)) if k]
        return len(parts) > 1 and all(p in keys for p in parts)

    def _text(self, result):
        limits = self.segment_limits
        return self.recognizer.extract_text(result, **limits) if limits else self.recognizer.extract_text(result)

    def process_segment(self, pcm, deferred_id=None):
        from shared.recording_trace import _trace
        trace = {"predicted_recipient": "", "predicted_sender": "", "roles_parsed": False} if self.recorder is not None else None
        token = _trace.set(trace)
        span = {}
        self._unavailable = False
        try:
            with runtime.asr_segment(pcm, self.sample_rate, self.segments) as span:
                self._process_segment(pcm, deferred_id)
        finally:
            _trace.reset(token)
            if self._unavailable:
                if deferred_id is None:
                    self._store_deferred(pcm)   # накопичений запис і так лишається deferred
                else:
                    self._deferred_idle_until = time.monotonic() + 10
            elif trace is not None and not self.abandon_event.is_set():
                from shared.diagnostics import _ASR_RECORD_FIELDS
                trace.update({key: value for key, value in span.items() if key in _ASR_RECORD_FIELDS})
                with runtime.lock:
                    trace["runtime"] = {key: value for key, value in runtime.gauges.items()
                                        if key in ("dictionaries.revision", "text_lists.revision", "runtime_settings.revision",
                                                   "audio.frames_dropped", "audio.segments_dropped")}
                vad = getattr(pcm, "vad", None)
                if vad is not None or deferred_id is None:
                    trace["vad"] = vad
                if getattr(pcm, "input", None) is not None:   # відкладене з архіву: вхід уже збережено
                    trace["input"] = pcm.input
                trace.update(session=runtime.session, min_rms=self.min_rms, normalize=self.normalize_audio,
                             garbage_limits=dict(self.garbage_limits))
                if deferred_id is not None:
                    self.deferred.finish_deferred(deferred_id, trace)   # той самий запис архіву, а не новий
                else:
                    self.recorder.submit(pcm, self.sample_rate, trace)


    def _process_segment(self, pcm, deferred_id=None):
        runtime.count("asr.segments")
        if self.text_lists is not None:
            try:
                self.text_lists.refresh()
            except Exception:
                runtime.count("text_lists.refresh_error")
                self.log.exception("Не вдалося оновити текстові списки; використовую попередні")
        for refresh in self.refreshers:
            try:
                refresh()
            except Exception:
                runtime.count("live_config.refresh_error")
                self.log.exception("Не вдалося оновити словники чи налаштування; використовую попередні")
        def is_current():
            return not self.abandon_event.is_set()

        if not is_current():
            runtime.count("asr.stale_generation")
            runtime.asr_status("stale")
            return

        vad = getattr(pcm, "vad", None)
        signal = vad.get("signal") if isinstance(vad, dict) else None
        if signal:
            self._process_signal(pcm, signal, vad)
            return

        audio, rms = prepare_audio(
            pcm, self.min_rms, self.normalize_audio
        )

        from shared.recording_trace import note
        note(prepared_peak=float(abs(audio).max()) if audio.size else 0.0)
        if self.debug_rms:
            self.log.info("rms=%.4f", rms)

        if audio.size == 0 or rms < self.min_rms:
            runtime.asr_status("low_rms")
            runtime.count("asr.low_rms")
            # Рівні відкинутих і прийнятих сегментів: чи не ріже MIN_RMS реальне мовлення.
            runtime.observe("asr.low_rms_level", rms)
            return
        runtime.observe("asr.accepted_rms_level", rms)

        if self.debug_audio and self.debug_audio_count < 12:
            try:
                paths = save_debug_audio(
                    pcm, audio, self.sample_rate,
                    self.debug_audio_count + 1,
                )
            except Exception:
                self.debug_audio = False
                self.log.exception('Помилка збереження діагностичного аудіо')
            else:
                self.debug_audio_count += 1
                self.log.info(
                    'Аудио #%d: %s | RMS=%.4f',
                    self.debug_audio_count, paths[0], rms,
                )

        self._whisper_called = True
        try:
            with runtime.timed("asr.whisper"):
                result = self.recognizer.transcribe(audio)
            raw_text = self._text(result)
            from shared.recording_trace import note
            limits = self.segment_limits or {}
            if limits:
                note(segment_limits=dict(limits))   # з якими порогами відсіяно — для lab.analysis filters
            if not raw_text and self.retry_without_prompt and getattr(self.recognizer, "prompt", "") and is_looped(
                    result, **({"compression_limit": limits["compression_limit"]} if "compression_limit" in limits else {})):
                runtime.count("asr.whisper_retry")
                with runtime.timed("asr.whisper_retry"):
                    retry = self.recognizer.transcribe(audio, prompt="")
                retry_text = self._text(retry)
                note(whisper_retry=bool(retry_text))
                if retry_text:
                    runtime.count("asr.whisper_retry_recovered")
                    result, raw_text = retry, retry_text
            whisper_segments = [{k: segment[k] for k in (
                "start", "end", "text", "avg_logprob", "no_speech_prob", "compression_ratio", "temperature") if k in segment}
                for segment in (result.get("segments", []) if isinstance(result, dict) else [])]
            note(raw_text=raw_text, whisper_segments=whisper_segments)
        except RecognizerUnavailable:
            # Вузол розшифровки (Mac) спить чи зайнятий: це не помилка моделі, фразу відкладаємо.
            self._whisper_called = False
            self._unavailable = True
            runtime.count("asr.recognizer_unavailable")
            return
        except Exception:
            self._whisper_failed = True
            runtime.asr_status("whisper_error")
            runtime.count("asr.whisper_error")
            self.log.exception(
                "Помилка розпізнавання Whisper; сегмент пропущено"
            )
            return

        if not is_current():
            runtime.asr_status("stale")
            return

        duration = len(pcm) / (2 * self.sample_rate)

        if not raw_text:
            runtime.asr_status("empty_text")
            runtime.count("asr.empty_text")
            return
        if looks_like_garbage(raw_text, duration, **self.garbage_limits):
            runtime.asr_status("garbage")
            runtime.count("asr.garbage_filtered")
            return
        if self._is_blacklisted(raw_text):
            runtime.asr_status("blacklist")
            runtime.count("asr.blacklist_filtered")
            return
        # Перелік назв словника, переписаний із підказки Whisper («…береза вишня клен»).
        try:
            dictionaries = tuple(
                d for d in (getattr(self.event_processor, n, None) for n in ("callsigns", "commands", "watch"))
                if isinstance(getattr(d, "names", None), (list, tuple, set, frozenset)))
            cleaned, echo = (strip_dictionary_echo(raw_text, dictionaries, self.echo_min_run)
                             if dictionaries and self.echo_min_run else (raw_text, False))
        except Exception:
            self.log.exception("Помилка перевірки переліку назв; текст передано далі без змін")
            cleaned, echo = raw_text, False
        if echo:
            runtime.count("asr.dictionary_echo")
            if not cleaned:
                runtime.asr_status("dictionary_echo")
                self.log.info("Відкинуто: перелік назв словника з підказки Whisper: %s", raw_text)
                return
            self.log.info("Прибрано перелік назв словника з підказки: %s -> %s", raw_text, cleaned)
            raw_text = cleaned
            if self._is_blacklisted(raw_text):
                runtime.asr_status("blacklist")
                runtime.count("asr.blacklist_filtered")
                return
        if self.low_confidence is not None and is_low_confidence_short(
                raw_text, whisper_segments, self.event_processor.callsigns, self.event_processor.commands,
                **self.low_confidence):
            runtime.asr_status("low_confidence")
            runtime.count("asr.low_confidence_filtered")
            self.log.info("Відкинуто: короткий текст із низькою впевненістю Whisper: %s", raw_text)
            return

        if not is_current():
            runtime.asr_status("stale")
            return

        self.log.info("Розпізнано (початкове): %s", raw_text)

        note(filtered_text=raw_text)
        fallback = False
        try:
            with runtime.timed("asr.correction_pipeline"):
                text = self.process_text(raw_text)
        except Exception:
            fallback = True
            runtime.count("asr.correction_error")
            self.log.exception(
                "Помилка корекції тексту; використовується початковий текст Whisper"
            )
            text = raw_text
        if self.daily_code_formatter is not None:
            try:
                recorded_at = self.deferred.created_at(deferred_id) if deferred_id is not None else time.time()
                if recorded_at is None:
                    self.log.warning("Час відкладеного запису недоступний; коди доби не застосовано")
                else:
                    text = self.daily_code_formatter(text, recorded_at)
            except (sqlite3.Error, OSError, ValueError) as exc:
                runtime.count("asr.daily_code_format_error")
                self.log.warning("Коди доби не застосовано: %s", type(exc).__name__)
        if not is_current():
            runtime.asr_status("stale")
            return
        from shared.recording_trace import note
        note(final_text=text)
        runtime.asr_text_ready(fallback=fallback)

        if self._dry:
            # Доробка накопиченого: текст і ролі лише в архіві, без подій і Telegram.
            try:
                self.event_processor.annotate(text)
            except Exception:
                runtime.count("asr.event_error")
                self.log.exception("Помилка аналізу відкладеного запису; лишається текст без нього")
            return
        try:
            with runtime.timed("asr.event_processing"):
                self.event_processor.process(text, pcm, raw_text=raw_text)
        except Exception:
            runtime.count("asr.event_error")
            self.log.exception(
                "Помилка обробки події; продовжуємо прослуховування ефіру"
            )

    def _process_signal(self, pcm, signal, vad):
        """Сигнал рації (shared/radio_signals.py): текст із налаштувань, без Whisper і виправлень."""
        from shared.recording_trace import note
        texts = self.signal_texts
        if texts is None:
            import config
            texts = {"ptt": config.SIGNAL_PTT_TEXT, "alert": config.SIGNAL_ALERT_TEXT}
        text = (texts.get(signal) or "").strip()
        runtime.count(f"asr.signal_{signal}")
        note(radio_signal=signal, signal_repeats=vad.get("repeats"), raw_text=text)
        if not text:
            runtime.asr_status("empty_text")
            return
        note(filtered_text=text, final_text=text)
        runtime.asr_text_ready()
        self.log.info("Сигнал рації (%s): %s", signal, text)
        if self._dry:
            return
        try:
            with runtime.timed("asr.event_processing"):
                self.event_processor.process(text, pcm, raw_text=text, signal=signal)
        except Exception:
            runtime.count("asr.event_error")
            self.log.exception("Помилка обробки події; продовжуємо прослуховування ефіру")

    def _tracked(self, pcm):
        """Обробка сегмента з відміткою початку й результату для контролю прогресу."""
        if self.health is None:
            self.process_segment(pcm)
            return
        self._whisper_called = False
        self._whisper_failed = False
        self.health.started()
        try:
            self.process_segment(pcm)
        finally:
            self.health.finished(
                None if not self._whisper_called else not self._whisper_failed
            )

    # ---------- Відкладене: вузол Whisper недоступний ----------
    def _store_deferred(self, pcm):
        """Фраза — в архів зі звуком і статусом «очікує розпізнавання»."""
        runtime.count("asr.deferred")
        if self.recorder is not None:
            captured_at = getattr(getattr(pcm, "timing", None), "audio_end_unix_s", None) or time.time()
            self.recorder.submit(pcm, self.sample_rate, {"status": "deferred", "capture_only": True,
                                                         "captured_at": captured_at, "session": runtime.session,
                                                         "vad": getattr(pcm, "vad", None),
                                                         "input": getattr(pcm, "input", None)})

    def _process_one_deferred(self):
        """У вільну хвилину — одну накопичену фразу: текст в архів, без подій і Telegram."""
        if time.monotonic() < self._deferred_idle_until:
            return False
        try:
            item = self.deferred.next_deferred()
        except Exception:
            self.log.exception("Не вдалося взяти накопичений запис з архіву")
            return False
        if item is None:
            self._deferred_idle_until = time.monotonic() + 30
            return False
        record_id, pcm = item
        self._dry = True
        try:
            self.process_segment(pcm, deferred_id=record_id)
            if not self._unavailable:
                runtime.count("asr.deferred_done")
        except sqlite3.Error:
            # Запис звуку лишається deferred: збій індексу не є помилкою Whisper.
            runtime.count("asr.deferred_store_error")
            self._deferred_idle_until = time.monotonic() + 5
            self.log.exception("Не вдалося зберегти результат накопиченого запису; спробу буде повторено")
        except Exception:
            runtime.count("asr.deferred_error")
            self.log.exception("Не вдалося розпізнати накопичений запис %s", record_id)
            try:
                self.deferred.finish_deferred(record_id, {"status": "whisper_error"})
            except Exception:
                self.log.exception("Не вдалося зафіксувати помилку розпізнавання запису %s", record_id)
        finally:
            self._dry = False
        return True
