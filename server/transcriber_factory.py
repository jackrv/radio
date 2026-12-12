import sqlite3
import time

from shared.pipeline import build_text_pipeline
from server.event_processor import EventProcessor
from server.transcriber import Transcriber
from shared.analyzer import correction_is_safe


from shared.event_store import save_event
from shared.word_rule_engine import apply_verified_word_rules
from shared.paths import place, root_of


def build_recognizer(config, log):
    """Донавчена Whisper tiny (config.TINY_MODEL_DIR) — та сама на будь-якому пристрої.

    Підказку tiny складає сама — лише з кодів доби запису. Модель вантажиться під час першого виклику;
    її наявність перевіряє служба під час старту."""
    from server.tiny_recognizer import TinyRecognizer
    return TinyRecognizer(config.TINY_MODEL_DIR, language=config.LANGUAGE, sample_rate=config.SR, log=log,
                          db_path=config.DB_PATH, threads=getattr(config, "TINY_THREADS", 2))


def build_transcriber(
    config,
    segments,
    callsigns,
    commands,
    watch,
    prompt,
    telegram_service,
    cooldown,
    log,
    health=None,
    recorder=None,
    abandon_event=None,
    radio_stream=None,
):
    """Создаёт компоненты распознавания без запуска рабочего цикла."""

    # Фрази-галюцинації, короткий шум і алиаси — з SQLite, оновлюються без перезапуску.
    from shared.text_lists import LiveTextLists
    from shared.dictionary_loader import LiveDictionaries
    from shared.runtime_settings import LiveRuntimeSettings
    text_lists = LiveTextLists(config.DB_PATH, log)
    text_lists.refresh(force=True)

    # Словники теж живі: усі споживачі отримують об’єкти, що дивляться на поточний знімок.
    live_dictionaries = LiveDictionaries(config.DB_PATH, callsigns, commands, watch, prompt, log)
    live_dictionaries.refresh(force=True)
    callsigns, commands, watch = live_dictionaries.dictionaries

    dictionaries = (callsigns, commands, watch)

    def apply_word_corrections(text):
        revised = apply_verified_word_rules(
            text,
            config.DB_PATH,
            dictionaries,
        )
        return revised, revised != text

    process_text = build_text_pipeline(
        correct_with_llm=None,   # Qwen — лише в лабораторії
        apply_learned_corrections=apply_word_corrections,
        dictionaries=dictionaries,
        correction_is_safe=correction_is_safe,
        log=log,
    )

    event_processor = EventProcessor(
        callsigns=callsigns,
        commands=commands,
        watch=watch,
        short_garbage=text_lists.short_garbage_view(),
        save_event=save_event,
        telegram_service=telegram_service,
        fresh=cooldown.fresh,
        select_recipients=telegram_service.recipients_for,
        rollback=cooldown.rollback,
        db_path=config.DB_PATH,
        log_callsigns_only=config.LOG_CALLSIGNS_ONLY,
        log=log,
        radio_stream=radio_stream,
    )

    recognizer = build_recognizer(config, log)

    worker = Transcriber(
        abandon_event=abandon_event,
        segments=segments,
        recognizer=recognizer,
        process_text=process_text,
        event_processor=event_processor,
        sample_rate=config.SR,
        min_rms=config.MIN_RMS,
        normalize_audio=True,
        debug_rms=False,
        blacklist=(),
        text_lists=text_lists,
        log=log,
        health=health,
        recorder=recorder,
    )
    code_format_cache = {}

    def format_confirmed_code_commas(text, recorded_at):
        from shared import daily_codes
        from shared.sqlite_connection import get_db

        day = daily_codes.local_day(recorded_at)
        now = time.monotonic()
        cached = code_format_cache.get(day)
        if cached is None or now - cached[0] >= 30:
            try:
                with get_db(config.DB_PATH) as db:
                    codes = tuple(daily_codes.read(db, day))
            except (sqlite3.Error, OSError, ValueError) as exc:
                log.warning("Коди доби для форматування не прочитано: %s", type(exc).__name__)
                return text
            code_format_cache[day] = (now, codes)
            if len(code_format_cache) > 14:
                oldest = min(code_format_cache, key=lambda value: code_format_cache[value][0])
                del code_format_cache[oldest]
        else:
            codes = cached[1]
        return daily_codes.remove_confirmed_code_commas(text, codes, dictionaries)

    worker.daily_code_formatter = format_confirmed_code_commas

    def apply_settings(values):
        # Застосовується в потоці розпізнавання перед наступним сегментом.
        if hasattr(cooldown, "cooldown_s"):
            cooldown.cooldown_s = values["COOLDOWN_S"]
        event_processor.log_callsigns_only = values["LOG_CALLSIGNS_ONLY"]
        worker.garbage_limits = {
            "min_words": values["GARBAGE_MIN_WORDS"],
            "min_unique_ratio": values["GARBAGE_MIN_UNIQUE_RATIO"],
            "max_words_per_s": values["GARBAGE_MAX_WORDS_PER_S"],
            "extra_words": values["GARBAGE_EXTRA_WORDS"],
        }
        worker.low_confidence = {"max_words": values["LOW_CONFIDENCE_MAX_WORDS"], "logprob": values["LOW_CONFIDENCE_LOGPROB"]}
        worker.min_rms = values["MIN_RMS"]
        worker.segment_limits = {"compression_limit": values["WHISPER_COMPRESSION_LIMIT"],
                                 "no_speech_prob": values["WHISPER_NO_SPEECH_PROB"],
                                 "no_speech_logprob": values["WHISPER_NO_SPEECH_LOGPROB"]}
        event_processor.reject_bare_callsign = values["REJECT_BARE_CALLSIGN"]
        worker.fresh_s = values["PHRASE_FRESH_S"]
        from shared import template_text
        template_text.DOUBLE_OVER = values["TEXT_FIX_DOUBLE_OVER"]
        template_text.JOIN_NUMBERS = values["TEXT_FIX_JOIN_NUMBERS"]
        template_text.I_BEFORE_CALLSIGN = values["TEXT_FIX_I_BEFORE_CALLSIGN"]
        worker.signal_texts = {"ptt": values["SIGNAL_PTT_TEXT"], "alert": values["SIGNAL_ALERT_TEXT"],
                              "denied": values["SIGNAL_DENIED_TEXT"]}
        # Служби: година кодів доби — тут же; строк і обсяг архіву — для наступного очищення.
        from shared.runtime_settings import apply_config
        apply_config(values, config)
        if recorder is not None:
            recorder.store.retention_days = values["RECORDINGS_RETENTION_DAYS"]
            recorder.store.max_bytes = config.RECORDINGS_MAX_BYTES

    live_settings = LiveRuntimeSettings(config.DB_PATH, apply_settings, log)
    live_settings.refresh(force=True)
    from pathlib import Path
    from shared.dictionary_number_evidence import load_rules
    def refresh_number_rules():
        archive=getattr(config,'RECORDINGS_DIR',place(root_of(config.DB_PATH), ".local-recordings"))
        callsigns.number_rules=load_rules(archive,callsigns,commands)
        from shared.diagnostics import runtime
        runtime.gauge('dictionary.number_rules',len(callsigns.number_rules))
    refresh_number_rules()
    worker.refreshers = (live_dictionaries.refresh, live_settings.refresh, refresh_number_rules)
    worker.live_dictionaries = live_dictionaries
    worker.live_settings = live_settings
    if recorder is not None:
        worker.deferred = recorder.store
    return worker
