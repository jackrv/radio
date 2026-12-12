"""Розпізнавання на Pi окремо від ефіру: черга фраз → Whisper tiny на Pi → архів, база.

Запуск: ``.venv/bin/python -m server.asr_service``. Модель — config.TINY_MODEL_DIR. Збій розпізнавання або
стара фраза — вона йде в архів як deferred і розпізнається пізніше без подій.
Сповіщення Telegram кладе в чергу бота (shared.bot_outbox); надсилає їх окрема служба server.bot_service.
"""
import logging
import os
import queue
import signal
import threading
import time
from pathlib import Path
from shared.paths import place

FRESH_S = 300   # типове; живе значення — PHRASE_FRESH_S у панелі (worker.fresh_s)
MAX_ATTEMPTS = 5


class SpoolRecorder:
    """Синхронний запис в архів: файл черги видаляється лише після нього."""

    def __init__(self, store, settings):
        self.store, self.settings = store, settings
        self.record_id = self.captured_at = None

    def submit(self, pcm, sr, data):
        self.store.save(pcm, sr, dict(data, captured_at=self.captured_at or time.time(), settings=self.settings),
                        record_id=self.record_id)


class AsrService:
    def __init__(self, spool, worker, recorder, log, fresh_s=FRESH_S):
        self.spool, self.worker, self.recorder, self.log, self.fresh_s = spool, worker, recorder, log, fresh_s
        self.attempts = {}

    def step(self):
        """Одна дія; True — була робота."""
        files = self.spool.files()
        if not files:
            return self.worker._process_one_deferred()
        # Свіжі — першими: накопичене не затримує поточний ефір.
        path = files[-1]
        try:
            record_id, pcm, rate, ended = self.spool.read(path)
        except FileNotFoundError:
            return True
        except ValueError:
            self.log.exception("Пошкоджена фраза в черзі: %s", path.name)
            self.spool.quarantine(path)
            return True
        self.recorder.record_id, self.recorder.captured_at = record_id, ended
        try:
            if self.recorder.store.exists(record_id):
                pass   # збій між записом в архів і видаленням файла
            elif time.time() - ended > getattr(self.worker, "fresh_s", self.fresh_s) or self.attempts.get(record_id):
                self.worker._store_deferred(pcm)   # стара чи повторна: без подій
            else:
                self.worker._tracked(pcm)   # з відміткою для контролю зависання й серії помилок
                if not self.recorder.store.exists(record_id):
                    raise OSError("Фразу не збережено в архів")
        except Exception:
            n = self.attempts[record_id] = self.attempts.get(record_id, 0) + 1
            self.log.exception("Фразу не оброблено (спроба %d)", n)
            if n >= MAX_ATTEMPTS:
                self.spool.quarantine(path)
                self.attempts.pop(record_id, None)
            return False
        finally:
            self.recorder.record_id = self.recorder.captured_at = None
        self.attempts.pop(record_id, None)
        path.unlink(missing_ok=True)
        return True

    def run(self, stop, tick=lambda: None):
        while not stop.is_set():
            tick()
            try:
                worked = self.step()
            except Exception:
                self.log.exception("Збій циклу розпізнавання")
                worked = False
            if not worked:
                stop.wait(1.0)


def main():
    from dotenv import load_dotenv

    import config
    from server.cooldown import Cooldown
    from server.recognition_health import RecognitionHealth
    from shared.instance_lock import OWNER_LOCK, acquire_instance_lock
    from server.log_security import configure_logging
    from shared.dictionary_loader import load_dictionaries
    from shared.event_store import init_db
    from server.management.settings import apply_startup_settings
    from shared.recordings import RecordingStore
    from server.segment_spool import SegmentSpool
    from server.transcriber_factory import build_transcriber
    from shared import conflict

    load_dotenv(config.BASE_DIR / ".env")
    from shared.bot_settings import bot_token
    token = bot_token(config.DB_PATH)   # із бази (майстер); старий .env — лише до перенесення
    from server.tiny_recognizer import model_label, tiny_model
    tiny = tiny_model(config)
    configure_logging(token, starting_message="Розпізнавання: Whisper tiny.")
    log = logging.getLogger("radio")
    if tiny is None:
        raise SystemExit(f"Немає моделі Whisper tiny: {config.TINY_MODEL_DIR}")
    lock = acquire_instance_lock(place(Path(config.BASE_DIR), OWNER_LOCK))
    if lock is None:
        conflict.stop("Інший приймач уже працює з цією базою")
    from shared.diagnostics import runtime
    runtime.configure(config.DIAGNOSTICS_PATH, retention_days=config.DIAGNOSTICS_HISTORY_DAYS,
                      max_sessions=config.DIAGNOSTICS_HISTORY_MAX_SESSIONS, max_history_bytes=config.DIAGNOSTICS_HISTORY_MAX_BYTES)
    init_db(config.DB_PATH)
    apply_startup_settings(config.DB_PATH, config)
    from shared.env_migration import migrate
    from shared.runtime_settings import apply_stored
    migrate(config.BASE_DIR, config.DB_PATH, log)   # старий .env → база, один раз
    apply_stored(config.DB_PATH, config)   # архів, коди доби, режим потоку — з панелі
    store = RecordingStore(config.RECORDINGS_DIR, retention_days=config.RECORDINGS_RETENTION_DAYS,
                           max_bytes=config.RECORDINGS_MAX_BYTES,
                           low_rms_retention_seconds=config.RECORDINGS_LOW_RMS_RETENTION_SECONDS)
    recorder = SpoolRecorder(store, {"MODEL_REPO": model_label(tiny),
                                     "LANGUAGE": config.LANGUAGE, "SR": config.SR})
    from shared.bot_outbox import BotSpool, SpoolTelegram, outbox_dir
    telegram = SpoolTelegram(BotSpool(outbox_dir(config.BASE_DIR)), config.DB_PATH, log)
    callsigns, commands, watch, prompt = load_dictionaries(config.DB_PATH, log)
    health = RecognitionHealth()
    from server.node_control import directory
    outbox = phrase_outbox(config, recorder, log)
    worker = build_transcriber(
        config=config, segments=queue.Queue(), callsigns=callsigns, commands=commands, watch=watch,
        prompt=prompt, telegram_service=telegram, cooldown=Cooldown(config.COOLDOWN_S), log=log, recorder=recorder,
        health=health, radio_stream=outbox)
    worker.recognizer.on_state = whisper_state(directory(config) / "whisper.json")
    try:
        worker.recognizer.warmup()   # модель у пам'яті до першої фрази
    except Exception:
        log.exception("Whisper tiny не завантажилася; спробую на першій фразі")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    signal.signal(signal.SIGINT, lambda *a: stop.set())
    log.info("Розпізнавання працює", extra={"console": True})
    from server.node_bridge import NodeBridge
    NodeBridge(config.DB_PATH, directory(config), config, log).start(stop)
    from server.asr_alerts import Alerts
    alerts = Alerts(telegram.notify_admin_async, log, health,
                    directory(config) / "state.json")
    threading.Thread(target=alerts.run, args=(stop,), name="asr-alerts", daemon=True).start()
    from shared.db_backup import start_backup_scheduler
    backup_stop = start_backup_scheduler(config.DB_PATH, place(config.BASE_DIR, ".local-backups"), log=log)
    try:
        from contextlib import ExitStack
        from server.radio_access import serve
        from shared.radio_access import socket_path

        with ExitStack() as services:
            try:
                services.enter_context(serve(socket_path(config.BASE_DIR), config.DB_PATH))
            except OSError as exc:
                log.warning("Служба дозволів радіоефіру недоступна: %s", type(exc).__name__)
            AsrService(SegmentSpool(spool_dir(config)), worker, recorder, log).run(stop, lambda: tick(runtime))
    finally:
        backup_stop.set()
        runtime.finish()
        os.close(lock)


def tick(runtime):
    """Кожен оберт циклу: знімок діагностики (не частіше 30 с)."""
    runtime.gauge("workers.transcriber_alive", True)
    runtime.flush()


def whisper_state(path):
    """Останній виклик Whisper — для схеми в панелі: стан, час і номер запиту, без текстів."""
    from server.node_control import write_json
    sent = 0

    def report(state):
        nonlocal sent
        sent += state == "sending"
        write_json(path, {"state": state, "at": time.time(), "sent": sent})
    return report


def phrase_outbox(config, recorder, log):
    """Тексти для телефону; збій тут не зупиняє розпізнавання."""
    from server.node_control import directory
    from server.phrase_feed import PhraseOutbox, feed_dir
    mode = config.RADIO_STREAM_MODE
    try:
        return PhraseOutbox(feed_dir(directory(config)), mode=mode, sample_rate=config.SR,
                            current=lambda: (recorder.record_id, recorder.captured_at))
    except (OSError, ValueError):
        log.exception("Тексти для телефону вимкнено")
        return None


def spool_dir(config):
    return os.environ.get("RADIO_SPOOL_DIR", "").strip() or place(Path(config.BASE_DIR), ".local-segment-spool")


if __name__ == "__main__":
    main()
