"""Тіньове розпізнавання готових WAV на Pi. Результати пишуться в окрему SQLite."""

import argparse
import json
import logging
import os
from pathlib import Path
import signal
import sqlite3
import threading
import time
import wave
from collections import Counter
from contextlib import closing
from statistics import median

from shared import daily_codes
from shared.audio import prepare_audio
from shared.instance_lock import acquire_instance_lock
from shared.paths import place
from shared.private_files import protect_existing
from shared.recordings import ID
from shared.sqlite_connection import read_only
from shared.text_metrics import edit_distance, metric_words
from shared.whisper_result import extract_text

MAX_WAIT_S = 300
SCAN_WINDOW_S = 3600
SAMPLE_RATE = 16000
LOG = logging.getLogger(__name__)


def open_results(path, now):
    protect_existing(path)
    results = sqlite3.connect(path)
    results.row_factory = sqlite3.Row
    try:
        protect_existing(path)
        results.execute("PRAGMA journal_mode=WAL")
        with results:
            results.execute("CREATE TABLE IF NOT EXISTS settings (first_capture_at REAL NOT NULL)")
            results.execute("""INSERT INTO settings SELECT ?
                               WHERE NOT EXISTS (SELECT 1 FROM settings)""", (now - MAX_WAIT_S,))
            results.execute("""CREATE TABLE IF NOT EXISTS clips (
                id TEXT PRIMARY KEY, captured_at REAL NOT NULL, seen_at REAL NOT NULL,
                finished_at REAL, audio_s REAL, inference_s REAL, status TEXT NOT NULL DEFAULT 'pending',
                raw_text TEXT, text TEXT
            )""")
            results.execute("CREATE INDEX IF NOT EXISTS shadow_pending ON clips(status, captured_at, id)")
            columns = {row[1] for row in results.execute("PRAGMA table_info(clips)")}
            # Оцінки сегментів — для перевірки правила вигадок на немовленні; prompted — чи була підказка кодів.
            for name, kind in (("segments", "TEXT"), ("prompted", "INTEGER")):
                if name not in columns:
                    results.execute(f"ALTER TABLE clips ADD COLUMN {name} {kind}")
        return results
    except BaseException:
        results.close()
        raise


def enqueue(archive, results, now):
    # Відлік за часом захоплення, а не за останнім ID: ASR може архівувати пізніші фрази першими.
    start = results.execute("SELECT first_capture_at FROM settings").fetchone()[0]
    with closing(read_only(archive / "index.sqlite3", timeout=2)) as source:
        rows = source.execute("SELECT id, created FROM recordings WHERE created >= ? AND created <= ?",
                              (max(start, now - SCAN_WINDOW_S), now)).fetchall()
    with results:
        results.executemany("INSERT OR IGNORE INTO clips (id,captured_at,seen_at) VALUES (?,?,?)",
                            ((ident, captured, now) for ident, captured in rows if ID.fullmatch(ident)))
        results.execute("""UPDATE clips SET status='expired', finished_at=?
                           WHERE status='pending' AND captured_at < ?""", (now, now - MAX_WAIT_S))


def code_prompt(db_path, cache=None, clock=time.monotonic):
    """prompt_for(captured_at): коди доби запису через кому (без постійних), як у навчанні tiny v2."""
    cache = {} if cache is None else cache

    def prompt_for(captured_at):
        day = daily_codes.local_day(captured_at)
        cached = cache.get(day)
        if cached is None or clock() - cached[0] >= 60:
            try:
                with closing(read_only(db_path, timeout=0.5)) as db:
                    row = db.execute("SELECT codes FROM daily_codes WHERE day=?", (day,)).fetchone()
                codes = json.loads(row[0]) if row else []
            except (sqlite3.Error, OSError, ValueError) as exc:
                LOG.warning("Коди доби для тіньової підказки не прочитано: %s", type(exc).__name__)
                codes = cached[1] if cached else []
            cache[day] = cached = (clock(), [c for c in codes if isinstance(c, str)])
        return ", ".join(cached[1]) or None

    return prompt_for


def recognize_next(archive, results, recognize, clock=time.time, prompt_for=None):
    item = results.execute("""SELECT id, captured_at FROM clips WHERE status='pending'
                              ORDER BY captured_at,id LIMIT 1""").fetchone()
    if item is None:
        return False
    ident = item["id"]
    prompt = prompt_for(item["captured_at"]) if prompt_for else None
    started = clock()
    raw = text = duration = segments = None
    try:
        with wave.open(str(archive / (ident + ".wav")), "rb") as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, SAMPLE_RATE):
                raise ValueError("Непідтримуваний WAV")
            frames = audio.getnframes()
            pcm = audio.readframes(frames)
            if not 0 < len(pcm) == 2 * frames:
                raise ValueError("Неповний WAV")
        duration = len(pcm) / (2 * SAMPLE_RATE)
    except FileNotFoundError:
        status = "missing"
    except (OSError, EOFError, ValueError, wave.Error):
        status = "invalid_audio"
    else:
        try:
            raw, text, *rest = recognize(prepare_audio(pcm, 0, True)[0], prompt)
            segments = json.dumps(rest[0]) if rest else None
        except (RuntimeError, ValueError) as exc:
            LOG.warning("Тіньове розпізнавання пропустило фрагмент: %s", type(exc).__name__)
            status = "recognition_error"
        else:
            status = "done"
    finished = clock()
    with results:
        results.execute("""UPDATE clips SET finished_at=?,audio_s=?,inference_s=?,status=?,raw_text=?,text=?,
                           segments=?,prompted=? WHERE id=?""",
                        (finished, duration, finished - started, status, raw, text, segments, int(bool(prompt)), ident))
    return True


def load_recognizer(model_path):
    from faster_whisper import WhisperModel

    model = WhisperModel(str(model_path), device="cpu", compute_type="int8", cpu_threads=2)

    def recognize(audio, prompt=None):
        segments, _ = model.transcribe(audio, language="uk", temperature=0.0, condition_on_previous_text=False,
                                       vad_filter=False, initial_prompt=prompt)
        parts = [{"text": s.text, "avg_logprob": s.avg_logprob,
                  "no_speech_prob": s.no_speech_prob, "compression_ratio": s.compression_ratio}
                 for s in segments]
        scores = [{k: round(s[k], 4) for k in ("avg_logprob", "no_speech_prob", "compression_ratio")} for s in parts]
        return " ".join(s["text"].strip() for s in parts).strip(), extract_text({"segments": parts}), scores

    return recognize


def completed_outputs(path, ids):
    if not ids or not path.is_file():
        return {}
    try:
        with closing(read_only(path, timeout=0.2)) as results:
            results.row_factory = sqlite3.Row
            rows = results.execute("""
                SELECT id, text, raw_text, finished_at FROM clips
                WHERE status='done' AND id IN (SELECT value FROM json_each(?))
            """, (json.dumps(ids),)).fetchall()
            return {row["id"]: dict(row) for row in rows}
    except sqlite3.Error:
        # Тіньова база може ще запускатися. Архів лишається доступним.
        return {}


def summary(archive, path):
    with closing(read_only(path)) as results:
        counts = dict(results.execute("SELECT status,count(*) FROM clips GROUP BY status").fetchall())
        results.execute("ATTACH DATABASE ? AS archive", ((archive / "index.sqlite3").resolve().as_uri() + "?mode=ro",))
        rows = results.execute("""
            SELECT c.captured_at, c.seen_at, c.finished_at, c.audio_s, c.inference_s, c.text,
                   r.reference, r.label, r.status,
                   json_extract(r.data, '$.final_text') AS mac_text
            FROM clips c LEFT JOIN archive.recordings r ON r.id=c.id WHERE c.status='done'
        """).fetchall()
    quality = Counter()
    for _, _, _, _, _, text, ref, label, status, mac_text in rows:
        if status == "deferred":
            continue
        if label == "speech" and ref is not None:
            words = metric_words(ref)
            tiny, mac = metric_words(text), metric_words(mac_text)
            quality.update(speech=1, reference_words=len(words), tiny_errors=edit_distance(words, tiny),
                           mac_errors=edit_distance(words, mac), tiny_exact=words == tiny, mac_exact=words == mac,
                           tiny_missed=not tiny, mac_missed=not mac)
        elif label in ("noise", "room"):
            quality.update(non_speech=1, tiny_false=bool(metric_words(text)), mac_false=bool(metric_words(mac_text)))
    duration = sum(row[3] for row in rows)
    return {"clips": counts, "reviewed": dict(quality),
            "median_delay_s": round(median(finished - captured for captured, _, finished, *_ in rows), 2) if rows else None,
            "median_archive_delay_s": round(median(seen - captured for captured, seen, *_ in rows), 2) if rows else None,
            "inference_rtf": round(sum(row[4] for row in rows) / duration, 3) if duration else None}


def main():
    import config

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="Лише зведення за результатами та розміткою")
    args = parser.parse_args()
    archive = Path(config.RECORDINGS_DIR)
    target = place(config.BASE_DIR, ".local-experiments") / "shadow-tiny"
    path = target / "results.sqlite3"
    if args.summary:
        print(json.dumps(summary(archive, path) if path.is_file() else {"clips": {}}, ensure_ascii=False))
        return 0

    os.umask(0o077)
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = acquire_instance_lock(target / "worker.lock")
    if lock is None:
        raise SystemExit("Тіньовий приймач уже запущено")
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    logging.basicConfig(level=logging.INFO)
    try:
        with closing(open_results(path, time.time())) as results:
            recognize = load_recognizer(target / "model")
            prompt_for = code_prompt(Path(config.DB_PATH))
            LOG.info("Тіньовий приймач tiny готовий")
            while not stopping.is_set():
                if (archive / "index.sqlite3").is_file():
                    enqueue(archive, results, time.time())
                    if recognize_next(archive, results, recognize, prompt_for=prompt_for):
                        continue
                stopping.wait(2)
    finally:
        os.close(lock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
