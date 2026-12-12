"""Бот Telegram окремою службою: слухач команд і правок, обслуговування, надсилання сповіщень.

Запуск: ``.venv/bin/python -m server.bot_service``. Розпізнавання кладе сповіщення в дискову чергу
(shared.bot_outbox), бот їх надсилає; зупинка чи перезапуск бота не зупиняє розпізнавання.
Без токена служба чекає, доки його збережуть у майстрі. Другий такий самий бот на іншому пристрої
зупиняє цю службу (shared.conflict).
"""
import logging
import os
import signal
import threading
import time
from pathlib import Path

from shared.paths import place

TICK_S = 0.5
TOKEN_WAIT_S = 10.0


class BotConflict(Exception):
    """Бот працює на іншому пристрої: служба зупиняється, щоб не дублювати сповіщення."""


class Bot:
    """Слухач Telegram з автоперезапуском і обслуговуванням."""

    def __init__(self, service, log):
        self.service, self.log, self.thread, self.next_start = service, log, None, 0.0

    def alive(self):
        return self.thread is not None and self.thread.is_alive()

    def tick(self):
        if getattr(self.service, "bot_conflict", False) is True:
            raise BotConflict
        self.service.start_maintenance()
        if (self.thread is None or not self.thread.is_alive()) and time.monotonic() >= self.next_start:
            if self.thread is not None:
                self.log.warning("Слухач Telegram зупинився; перезапуск")
            self.next_start = time.monotonic() + 10
            self.thread = threading.Thread(target=self.service.callback_listener, name="telegram-listener", daemon=True)
            self.thread.start()


def poll_bot(token):
    import requests
    try:
        return requests.get(f"https://api.telegram.org/bot{token}/getUpdates", params={"timeout": 5, "limit": 1},
                            timeout=15).status_code
    except requests.RequestException:
        raise OSError("Telegram недоступний") from None   # без URL: у ньому токен


def wait_token(read, stop, prune, wait_s=TOKEN_WAIT_S):
    """Токен або None, якщо службу зупинили; поки чекаємо — прибираємо застарілі сповіщення."""
    while not stop.is_set():
        token = read()
        if token:
            return token
        prune()
        stop.wait(wait_s)
    return None


def prune(spool, now=None):
    """Без бота: прибрати сповіщення, яким уже не час."""
    from shared.bot_outbox import MAX_AGE_S
    from shared.diagnostics import runtime
    now = time.time() if now is None else now
    for path in spool.files():
        try:
            if now - path.stat().st_mtime > MAX_AGE_S:
                path.unlink(missing_ok=True)
                runtime.count("telegram.outbox_stale")
        except FileNotFoundError:
            continue


def main():
    from dotenv import load_dotenv

    import config
    from server.log_security import configure_logging
    from shared import conflict
    from shared.bot_outbox import BotSpool, drain, outbox_dir
    from shared.bot_settings import bot_token
    from shared.diagnostics import runtime
    from shared.event_store import init_db
    from shared.instance_lock import acquire_instance_lock

    load_dotenv(config.BASE_DIR / ".env")
    root = Path(config.BASE_DIR)
    token = bot_token(config.DB_PATH)   # із бази (майстер); старий .env — лише до перенесення
    configure_logging(token, starting_message="Бот Telegram.")
    log = logging.getLogger("radio")
    lock = acquire_instance_lock(place(root, "bot.lock"))
    if lock is None:
        conflict.stop("Бот уже працює на цьому пристрої")
    runtime.configure(place(root, "diagnostics-bot.json"), history_dir=place(root, "diagnostics-bot"),
                      retention_days=config.DIAGNOSTICS_HISTORY_DAYS, max_sessions=config.DIAGNOSTICS_HISTORY_MAX_SESSIONS,
                      max_history_bytes=config.DIAGNOSTICS_HISTORY_MAX_BYTES)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    signal.signal(signal.SIGINT, lambda *a: stop.set())
    spool = BotSpool(outbox_dir(root))
    telegram = None
    try:
        init_db(config.DB_PATH)
        if not token:
            log.warning("Бота не під'єднано: чекаю токен (панель → Налаштування → Майстер)")
            token = wait_token(lambda: bot_token(config.DB_PATH), stop, lambda: prune(spool))
            if token is None:
                return
        if conflict.bot_busy(lambda: poll_bot(token)):
            conflict.stop("Бот уже працює на іншому пристрої; службу не запущено. Зупиніть його там і запустіть цю вручну")
        from server.telegram import TelegramService
        telegram = TelegramService(bot_token=token, sample_rate=config.SR, db_path=config.DB_PATH, log=log)
        telegram.archive_root = config.RECORDINGS_DIR
        bot = Bot(telegram, log)
        log.info("Бот Telegram працює", extra={"console": True})
        while not stop.is_set():
            bot.tick()
            drain(spool, telegram, log)
            runtime.gauge("workers.telegram_alive", bot.alive())
            runtime.gauge("telegram.outbox_files", len(spool.files()))
            runtime.flush()
            stop.wait(TICK_S)
    except BotConflict:
        conflict.stop("Бот працює на іншому пристрої; службу зупинено")
    finally:
        if telegram is not None:
            telegram.shutdown(timeout=10.0)
        runtime.finish()
        os.close(lock)


if __name__ == "__main__":
    main()
