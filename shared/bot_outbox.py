"""Дискова черга від розпізнавання до бота Telegram: файл = одне сповіщення, без SQLite.

Розпізнавання не тримає з'єднання з Telegram: голосові й службові повідомлення кладе сюди,
служба бота (server.bot_service) надсилає й видаляє. Запис атомарний (тимчасовий файл → fsync →
rename); бот, зупинений довше за MAX_AGE_S, старих сповіщень не надсилає.
"""
import json
import os
import struct
import time
import uuid
from pathlib import Path

from shared.diagnostics import runtime
from shared.paths import place
from shared.telegram_outbox import phrase_for_fix, recipients_for

MAX_BYTES = 200 * 1024 ** 2
MAX_AGE_S = 15 * 60   # давнє сповіщення вже не новина


def outbox_dir(root):
    return place(Path(root), "bot-outbox")


class BotSpool:
    def __init__(self, directory, max_bytes=MAX_BYTES):
        self.root, self.max_bytes = Path(directory), max_bytes
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def files(self):
        return sorted(self.root.glob("*.msg"))

    def put(self, job, pcm=b"", now=None):
        """Повертає ID сповіщення; OSError — диск недоступний."""
        head = json.dumps({**job, "at": time.time() if now is None else now}, ensure_ascii=False).encode()
        ident = uuid.uuid4().hex[:16]
        name = f"{time.time_ns():020d}-{ident}"
        temp = self.root / (name + ".tmp")
        with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            out.write(struct.pack("<I", len(head)) + head + bytes(pcm))
            out.flush()
            os.fsync(out.fileno())
        os.rename(temp, self.root / (name + ".msg"))
        self._limit()
        return ident

    def _limit(self):
        files = [(f, f.stat().st_size) for f in self.files() if f.exists()]
        total = sum(size for _, size in files)
        for path, size in files[:-1]:   # найновіше не чіпаємо
            if total <= self.max_bytes:
                break
            path.unlink(missing_ok=True)
            runtime.count("telegram.outbox_dropped_oldest")
            total -= size

    @staticmethod
    def read(path):
        """(job, pcm); ValueError — файл пошкоджено."""
        raw = Path(path).read_bytes()
        try:
            size = struct.unpack_from("<I", raw)[0]
            job = json.loads(raw[4:4 + size])
            if not isinstance(job, dict) or job.get("kind") not in ("voice", "admin"):
                raise ValueError
        except (struct.error, TypeError, ValueError) as exc:
            raise ValueError("Пошкоджене сповіщення в черзі бота") from exc
        return job, raw[4 + size:]


class SpoolTelegram:
    """Те, що розпізнаванню потрібно від Telegram: отримувачі й ID фраз — із бази, надсилання — в чергу."""

    def __init__(self, spool, db_path, log):
        self.spool, self.db_path, self.log = spool, db_path, log

    def recipients_for(self, wants):
        return recipients_for(self.db_path, wants, self.log)

    def register_phrase_for_fix(self, text, event_id):
        return phrase_for_fix(self.db_path, text, event_id, self.log)

    def notify(self, watch_str, to_str, from_str, text, pcm, fix_id=None, recipients=(), commands_str=""):
        if not recipients:
            runtime.count("telegram.notify_skipped_off")
            return None
        job = {"kind": "voice", "watch": watch_str, "to": to_str, "from": from_str, "text": text,
               "commands": commands_str, "fix_id": fix_id, "recipients": list(recipients)}
        return self._put(job, pcm)

    def notify_admin_async(self, text):
        return self._put({"kind": "admin", "text": text})

    def _put(self, job, pcm=b""):
        try:
            ident = self.spool.put(job, pcm)
        except OSError:
            runtime.count("telegram.outbox_write_failed")
            self.log.exception("Не вдалося покласти сповіщення в чергу бота")
            return None
        runtime.count("telegram.outbox_put")
        return ident


def drain(spool, telegram, log, now=None, max_age_s=MAX_AGE_S):
    """Передати черзі бота все, що вона прийме; повертає кількість переданих. Порядок — за часом."""
    sent = 0
    for path in spool.files():
        if telegram.outbox_full():
            break
        try:
            job, pcm = spool.read(path)
        except FileNotFoundError:
            continue
        except ValueError:
            runtime.count("telegram.outbox_corrupt")
            log.warning("Пошкоджене сповіщення в черзі бота: %s", path.name)
            path.unlink(missing_ok=True)
            continue
        age = (time.time() if now is None else now) - float(job.get("at") or 0)
        if age > max_age_s:
            runtime.count("telegram.outbox_stale")
            path.unlink(missing_ok=True)
            continue
        if job["kind"] == "admin":
            telegram.notify_admin_async(job.get("text") or "")
        else:
            telegram.notify(job.get("watch") or "Ефір", job.get("to"), job.get("from"), job.get("text") or "", pcm,
                            fix_id=job.get("fix_id"), recipients=job.get("recipients") or (),
                            commands_str=job.get("commands") or "")
        path.unlink(missing_ok=True)
        sent += 1
    return sent
