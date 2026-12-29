"""Радіовузол без розпізнавання: захоплення → VAD → потоки для iPhone + PTT.

Те, що переїде на Raspberry Pi 5 поруч із рацією: не потрібні Mac, Whisper,
база подій і Telegram. Працюють «Наживо», передача з iPhone на вихід звуку з ключем PTT і напівдуплекс.
«Відібрані» й тексти приходять файлами від server.asr_service (phrase_feed); без неї канал порожній.

Розпізнавання підключається через ``segment_sink`` (готовий VAD-сегмент PCM16):
зараз сегменти відкидаються; далі — надсилання на Mac (черга з підтвердженням)
або локальна модель. Див. docs/ideas.md «Радіовузол на RPi5».

Запуск: ``.venv/bin/python -m server.radio_node``. Не запускайте поруч із
другим вузлом на тому самому пристрої: обидва захоплюють мікрофон і займають порт потоку.
"""

import logging
import os
import queue
import subprocess
import threading
from shared.paths import place


def signal_factory(config):
    """Сигнали тангенти й повідомлення рації — окремими сегментами; RADIO_SIGNALS=False вимикає."""
    if not getattr(config, "RADIO_SIGNALS", True):
        return None
    from shared.radio_signals import SignalDetector
    return lambda: SignalDetector(config.SR)


def build_node(config, log, *, segment_sink=None, stream_starter=None, supervisor_cls=None, control=None):
    """Збирає вузол; повертає (supervisor, stream) або (None, None), якщо потік не стартував."""
    from server.bounded_queue import DropOldestQueue
    from server.segment_timing import capture_frame
    from shared.audio_devices import configured, input_stream_factory
    from shared.radio_stream import start_radio_stream
    from server.level_meter import LevelMeter
    from server.radio_message import RadioMessageDetector

    if supervisor_cls is None:
        from server.supervisor import ApplicationSupervisor as supervisor_cls

    stream = (stream_starter or start_radio_stream)(config, log)
    if stream is None:
        return None, None


    from server.mobile_selection import reader
    stream.selection = reader(config.RECORDINGS_DIR, getattr(config, "DB_PATH", None)) if hasattr(config, "RECORDINGS_DIR") else None

    stream.level = meter = LevelMeter()
    frames = DropOldestQueue(100)
    segments = DropOldestQueue(5)
    stop = threading.Event()
    messages = RadioMessageDetector(config.SR)

    def on_received_audio(frame):
        if messages.feed(frame, frame.captured_at):
            stream.publish_radio_message()

    def on_audio(indata, frame_count, time_info, status):
        if status:
            log.warning("Стан аудіопотоку: %s", status)
        frame = capture_frame(bytes(indata), frame_count, config.SR, time_info)
        unfiltered = getattr(indata, "unfiltered", None)
        if unfiltered is not None:   # зріз гулу: детектор сигналів рації дивиться на звук до нього
            frame.unfiltered = bytes(unfiltered)
        frames.put(frame)
        meter.add(frame)

    live_audio = stream.live_audio
    if control is not None:
        from server.live_gate import LiveGate
        live_audio = LiveGate(stream.live_audio, control.live_min_rms, config.SR)

    def consume_segments():
        """Замість Whisper: передати сегмент далі (або відкинути, поки приймача тексту немає)."""
        while not stop.is_set():
            try:
                item = segments.get(timeout=0.5)
            except queue.Empty:
                continue
            meter.segment(item)
            if segment_sink is not None:
                try:
                    segment_sink(item)
                except Exception:
                    log.exception("Радіовузол: помилка передачі сегмента на розпізнавання")

    supervisor = supervisor_cls(
        frames=frames,
        segments=segments,
        on_audio=on_audio,
        transcriber=consume_segments,
        telegram_listener=None,
        sample_rate=config.SR,
        frame_ms=config.FRAME_MS,
        frame_len=config.FRAME_LEN,
        vad_level=config.VAD_LEVEL,
        preroll_ms=config.PREROLL_MS,
        silence_end_ms=config.SILENCE_END_MS,
        min_speech_ms=config.MIN_SPEECH_MS,
        max_segment_s=config.MAX_SEGMENT_S,
        log=log,
        stream_factory=input_stream_factory(configured("RADIO_INPUT_DEVICE", config), log,
                                            highpass=getattr(config, "RADIO_HIGHPASS", False),
                                            on_open=mixer_setup(config, control, log)),
        on_live_audio=live_audio,
        on_received_audio=on_received_audio,
        input_muted=stream.input_muted,
        signal_detector_factory=signal_factory(config),
        transcriber_stop=stop.set,
        transcriber_abandon=stop.set,
        **({} if control is None else {"pause_checker": control.request, "runtime_state": control,
                                       "on_suspension": control.record_gap,
                                       "heartbeat_context": lambda: control.heartbeat(log=log)}),
    )
    return supervisor, stream




def mixer_setup(config, control, log):
    """Підсилення й AGC з панелі — на карту при кожному відкритті входу (ввімкнення, перепідключення USB)."""
    def value(key, default):
        default = getattr(config, key, default)
        return control.current(key, default) if hasattr(control, "current") else default

    def apply(device):
        from shared import mixer
        try:
            mixer.apply(device, value("RADIO_INPUT_GAIN", -1), value("RADIO_INPUT_AGC", False))
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("Підсилення входу не виставлено: %s", exc, extra={"console": True})
    return apply


def main():
    import config
    from server.log_security import configure_logging

    configure_logging("", starting_message="Радіовузол без розпізнавання; чекаємо аудіовхід (USB-карта).")
    log = logging.getLogger("radio.node")
    from server.node_control import NodeControl, directory
    from server.phrase_feed import PhraseInbox, feed_dir
    control = NodeControl(directory(config))
    control.apply_startup(config)   # звук і служби з панелі — до всього, що їх читає
    # Готові сегменти — у спул на диску; розпізнавання (radio345-asr) забирає їх звідти.
    from server.segment_spool import SegmentSpool
    spool = SegmentSpool(os.environ.get("RADIO_SPOOL_DIR", "").strip() or place(config.BASE_DIR, ".local-segment-spool"))
    from shared.audio_devices import configured, current_input
    profile = configured("RADIO_CAPTURE_PROFILE", config)
    def source():
        # Зріз гулу змінює звук: записи несуть позначку, щоб аналіз їх розрізняв.
        data = {"device": current_input(), "profile": profile}
        if getattr(config, "RADIO_HIGHPASS", False):
            from shared.highpass import CUTOFF_HZ
            data["highpass_hz"] = CUTOFF_HZ
            from shared.highpass import NOTCH_HZ, notch_sections
            if notch_sections(config.SR) is not None:
                data["notch_hz"] = list(NOTCH_HZ)
        return data
    sink = lambda item: spool.put(item, config.SR, source())
    if config.RADIO_HIGHPASS:
        from shared.highpass import NOTCH_HZ, notch_sections
        notches = "вирізи " + "/".join(map(str, NOTCH_HZ)) + " Гц" if notch_sections(config.SR) is not None \
            else "без вирізів 250–550 Гц: немає scipy"
        log.info("Зріз гулу нижче 200 Гц увімкнено; %s", notches, extra={"console": True})
    supervisor, stream = build_node(config, log, segment_sink=sink, control=control)
    if supervisor is None:
        log.error("Радіовузол не запущено: потік недоступний (Tailscale? порт зайнятий?)",
                  extra={"console": True})
        raise SystemExit(1)
    texts_stop = threading.Event()
    texts = PhraseInbox(feed_dir(directory(config)), stream, log).start(texts_stop)
    log.info("Радіовузол працює без розпізнавання (Ctrl+C — вихід)", extra={"console": True})
    try:
        supervisor.run()
    finally:
        texts_stop.set()
        texts.join(2)
        stream.stop()


if __name__ == "__main__":
    main()
