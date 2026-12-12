"""Private, bounded audio review corpus. Operator references never train rules."""
import json
import math
import os
from pathlib import Path
import queue
import re
import sqlite3
import threading
import time
import uuid
import wave
from contextlib import closing, contextmanager

import numpy as np
from shared.text_metrics import error_rates, metric_words
from shared.paths import place, root_of
from shared.private_files import private_open
from shared.sqlite_connection import read_only

UNSET = object()
NON_SPEECH = ("noise", "room")  # «noise» приймаємо від старих клієнтів.


def _merge_noise_labels(db, path):
    if db.execute("PRAGMA user_version").fetchone()[0] >= 1:
        return
    db.execute("BEGIN IMMEDIATE")
    if db.execute("PRAGMA user_version").fetchone()[0] < 1:
        if db.execute("SELECT 1 FROM recordings WHERE label='noise' LIMIT 1").fetchone():
            backups = place(root_of(path.parent), ".local-backups", allow_legacy=False)
            backups.mkdir(mode=0o700, parents=True, exist_ok=True)
            backup = backups / f"archive-before-noise-merge-{uuid.uuid4().hex}.sqlite3"
            os.close(private_open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
            try:
                # Окремий SQLite reader: Backup API не читає з’єднання з активним write lock.
                with closing(read_only(path)) as source, closing(sqlite3.connect(backup)) as target:
                    source.backup(target)
                    if target.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                        raise ValueError("Копія індексу архіву не пройшла перевірку")
            except BaseException:
                backup.unlink(missing_ok=True)
                raise
            db.execute("UPDATE recordings SET label='room' WHERE label='noise'")
        db.execute("PRAGMA user_version=1")
    db.commit()


# Групи для розмітки тексту: Whisper щось розпізнав (або зациклився на довгому
# мовленні) і запис довший за 2 с; «Ефір» — серед них ті, де є позивний чи подія.
SPEECH_GROUP = ("(status IN ('ready','empty_text') "
                "AND COALESCE(json_extract(data,'$.signal.duration_s'),0) > 2.0)")
RADIO_GROUP = ("(json_extract(data,'$.fix_id') IS NOT NULL "
               "OR COALESCE(json_extract(data,'$.predicted_recipient'),'') <> '' "
               "OR COALESCE(json_extract(data,'$.predicted_sender'),'') <> '')")
# Черговість при нестачі місця: першим зберігається ефір, потім інше мовлення,
# останнім — відсіяне програмою (тиша, закороткі, чорний список…). Розмічене не видаляється.
PRUNE_TIER_SQL = f"CASE WHEN {RADIO_GROUP} THEN 0 WHEN {SPEECH_GROUP} THEN 1 ELSE 2 END"
PRUNE_TIERS = ("radio", "speech", "filtered")


def plan_prune(rows, *, cutoff, max_bytes, expired_ids=()):
    """Що видалити: rows — (id, created, bytes, reviewed, tier).

    Розмічене не видаляється й першим займає місце в ліміті. Неразмічене старше за
    строк видаляється завжди. Решта лишається, поки вміщується в ліміт, у порядку:
    ефір → інше мовлення → відсіяне, у кожній групі новіші першими. Тож при нестачі
    місця першим іде відсіяне програмою, а ефір — останнім.
    expired_ids додає коротші строки окремих статусів, не змінюючи пріоритетів.
    """
    used = sum(size for _, _, size, reviewed, _ in rows if reviewed)
    delete = []
    for record_id, created, size, _, tier in sorted((r for r in rows if not r[3]), key=lambda r: (r[4], -r[1])):
        if record_id in expired_ids or created < cutoff or used + size > max_bytes:
            delete.append((record_id, size, tier))
        else:
            used += size
    return delete


# Види для панелі: архів ділиться на три частини без перетину — ефір (позивний чи
# подія), інше мовлення, усе відсіяне. Ключ -> (стан перевірки, умова).
VIEWS = {
    "radio": ("pending", RADIO_GROUP),
    "speech": ("pending", f"({SPEECH_GROUP} AND NOT {RADIO_GROUP})"),
    "deferred": ("pending", "status='deferred'"),
    "captured": ("all", "status='deferred' OR json_extract(data,'$.capture_only')=1 OR json_extract(data,'$.deferred')=1"),
    "filtered": ("pending", f"(status<>'deferred' AND NOT {SPEECH_GROUP} AND NOT {RADIO_GROUP})"),
    "reviewed": ("reviewed", "1"),                                   # за часом розмітки, останні першими
    "miniapp": ("reviewed", "reference_source='miniapp'"),           # еталон — правка з Mini App
    "telegram": ("all", "json_extract(data,'$.fix_id') IS NOT NULL"),   # усе, що надіслано в Telegram
    "all": ("all", "1"),
    # «Перевірити»: де помиляється програма або розмітка неповна.
    "false_text": ("reviewed", "label='room' AND TRIM(COALESCE(json_extract(data,'$.final_text'),''))<>''"),
    "missed": ("reviewed", "label='speech' AND TRIM(COALESCE(json_extract(data,'$.final_text'),''))=''"
                           " AND TRIM(COALESCE(json_extract(data,'$.raw_text'),''))=''"),
    "no_roles": ("reviewed", "label='speech' AND reference_recipient IS NULL AND COALESCE(multiple_messages,0)=0"),
    "unclear": ("reviewed", "label='unclear'"),
}
_REVIEW_SQL = {"all": "1", "pending": "reference IS NULL", "reviewed": "reference IS NOT NULL"}
# Розмічені: період і порядок — за часом розмітки, а не запису (зверху щойно зроблене).
_TIME_COLUMN = {"reviewed": "reviewed_at", "miniapp": "reviewed_at"}
# Упевненість Whisper — середня ймовірність слів по сегментах (ближче до 0 — упевненіше); без тексту — найменш упевнено.
CONFIDENCE_SQL = "(SELECT AVG(json_extract(value,'$.avg_logprob')) FROM json_each(data,'$.whisper_segments'))"
ID = re.compile(r"[0-9a-f]{32}\Z")



def json_values(value):
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: json_values(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_values(item) for item in value]
    return value

def signal_metrics(pcm, sr):
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
    if not x.size:
        return {"duration_s": 0}
    window = max(1, sr * 30 // 1000)
    frames = [float(np.sqrt(np.mean(x[i:i + window] ** 2))) for i in range(0, len(x), window)]
    rms = float(np.sqrt(np.mean(x ** 2)))
    return {"duration_s": len(x) / sr, "rms": rms, "rms_dbfs": 20 * math.log10(max(rms, 1e-10)),
            "peak": float(np.max(np.abs(x))), "clipping_ratio": float(np.mean(np.abs(x) >= 0.999)),
            "dc_offset": float(np.mean(x)), "zero_ratio": float(np.mean(x == 0)),
            "frame_rms_p10": float(np.percentile(frames, 10)), "frame_rms_p90": float(np.percentile(frames, 90))}


def scores(reference, hypothesis):
    # Non-speech references have no WER denominator; report false text separately.
    from shared.word_learning import number_groups
    return {**error_rates(reference, hypothesis),
            "number_match": number_groups(reference) == number_groups(hypothesis)}


_SEARCH_ID = re.compile(r"[0-9a-f]{4,32}")
_SEARCH_EVENT = re.compile(r"(?:№|#|db:)\s*([1-9][0-9]{0,17})")


def search_condition(query):
    """Умова SQL для пошуку: «1a2b3c4d, 5e6f7a8b», «№82» або шматок тексту.

    Якщо всі слова запиту — ID записів (від 4 шістнадцяткових знаків, з початку)
    чи номери подій, шукаються будь-які з них. Весь запит завжди шукається й як
    шматок еталона або тексту Whisper без урахування регістру: «5316» — і число.
    """
    text = query.strip().casefold()
    text_condition = ("instr(casefold(COALESCE(reference,'') || ' ' || "
                      "COALESCE(json_extract(data,'$.raw_text'),'')), ?) > 0")
    terms = [t for t in re.split(r"[\s,;]+", text) if t]
    ids, events = [], []
    for term in terms:
        event = _SEARCH_EVENT.fullmatch(term)
        if event:
            events.append(f"db:{event[1]}")
        elif _SEARCH_ID.fullmatch(term):
            ids.append(term)
        else:
            break
    else:
        conditions = ["id LIKE ?"] * len(ids) + ["json_extract(data,'$.fix_id')=?"] * len(events)
        return " OR ".join([*conditions, text_condition]), (*(f"{i}%" for i in ids), *events, text)
    return text_condition, (text,)


class RecordingStore:
    def __init__(self, directory, *, retention_days=7, max_bytes=1024 ** 3,
                 low_rms_retention_seconds=None):
        if low_rms_retention_seconds is None:
            import config
            low_rms_retention_seconds = config.RECORDINGS_LOW_RMS_RETENTION_SECONDS
        if not math.isfinite(low_rms_retention_seconds) or low_rms_retention_seconds <= 0:
            raise ValueError('Строк зберігання low_rms має бути додатним і скінченним')
        self.root = Path(directory)
        self.retention_days = retention_days
        self.max_bytes = max_bytes
        self.low_rms_retention_seconds = low_rms_retention_seconds

    @contextmanager
    def connect(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.is_symlink():
            raise ValueError("Recording directory must not be a symlink")
        self.root.chmod(0o700)
        path = self.root / "index.sqlite3"
        if path.is_symlink():
            raise ValueError("Recording database must not be a symlink")
        db = sqlite3.connect(path, timeout=5)
        try:
            path.chmod(0o600)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout=5000")
            # Лабораторія й панель читають індекс, поки приймач записує нові фрагменти.
            db.execute("PRAGMA journal_mode=WAL")
            db.create_function("casefold", 1, lambda value: (value or "").casefold(), deterministic=True)
            db.execute("""CREATE TABLE IF NOT EXISTS recordings (
                id TEXT PRIMARY KEY, created REAL NOT NULL, status TEXT NOT NULL,
                bytes INTEGER NOT NULL, data TEXT NOT NULL, reference TEXT,
                label TEXT, revision INTEGER NOT NULL DEFAULT 0, reviewed_at REAL,
                reference_recipient TEXT, reference_sender TEXT, multiple_messages INTEGER,
                reference_source TEXT)""")
            _merge_noise_labels(db, path)
            added = {"reference_recipient": "TEXT", "reference_sender": "TEXT", "multiple_messages": "INTEGER",
                     "reference_source": "TEXT"}
            columns = {row[1] for row in db.execute("PRAGMA table_info(recordings)")}
            if not set(added) <= columns:
                db.execute("BEGIN IMMEDIATE")
                columns = {row[1] for row in db.execute("PRAGMA table_info(recordings)")}
                for name, kind in added.items():
                    if name not in columns:
                        db.execute(f"ALTER TABLE recordings ADD COLUMN {name} {kind}")
                db.commit()
            db.execute('CREATE INDEX IF NOT EXISTS recordings_created ON recordings(created,id)')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def exists(self, record_id):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM recordings WHERE id=?", (record_id,)).fetchone() is not None

    def save(self, pcm, sr, data, record_id=None):
        """``record_id`` задає черга Pi: повторне збереження тієї самої фрази не створює дубля."""
        if record_id is not None and self.exists(record_id):
            return record_id
        record_id = record_id or uuid.uuid4().hex
        if (self.root / (record_id + ".wav")).exists():   # обрив до commit: рядка немає, файл лишився
            (self.root / (record_id + ".wav")).unlink()
        target = self.root / (record_id + ".wav")
        data = json_values(dict(data, signal=signal_metrics(pcm, sr), sample_rate=sr))
        created = data.get("captured_at")
        if type(created) not in (int, float) or not math.isfinite(created) or created <= 0:
            created = time.time()
        made_file = False
        try:
            with self.connect() as db:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                made_file = True
                with os.fdopen(fd, "wb") as output:
                    with wave.open(output, "wb") as wav:
                        wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(sr)
                        wav.writeframes(pcm)
                db.execute("INSERT INTO recordings(id,created,status,bytes,data) VALUES(?,?,?,?,?)",
                           (record_id, created, data.get("status", "error"), target.stat().st_size,
                            json.dumps(data, ensure_ascii=False, allow_nan=False)))
        except BaseException:
            # Помилка commit теж тут: файл без рядка SQLite не стає невидимою сиротою.
            if made_file:
                target.unlink(missing_ok=True)
            raise
        try:
            self.prune()
        except (OSError, sqlite3.Error):
            # Запис уже збережено. Повтор save створив би дублікат через збій прибирання.
            import logging
            from shared.diagnostics import runtime
            runtime.count("recordings.prune_error")
            logging.getLogger("radio").exception("Аудіо збережено, але очищення архіву не завершено")
        return record_id

    # ---------- Режим «лише запис»: накопичене чекає розпізнавання ----------
    def created_at(self, record_id):
        """Час запису відкладеної фрази, щоб застосувати саме її коди доби."""
        with self.connect() as db:
            row = db.execute("SELECT created FROM recordings WHERE id=?", (record_id,)).fetchone()
        return float(row[0]) if row else None

    def capture_summary(self):
        """Лише збережене в архіві, а не кількість спроб передати звук у чергу."""
        with self.connect() as db:
            row = db.execute("""SELECT COUNT(*), COALESCE(SUM(status='deferred'),0), MAX(created),
                COALESCE(SUM(json_extract(data,'$.signal.duration_s')),0)
                FROM recordings WHERE status='deferred' OR json_extract(data,'$.capture_only')=1
                    OR json_extract(data,'$.deferred')=1""").fetchone()
        return {"saved": row[0], "pending": row[1], "processed": row[0]-row[1],
                "last_recorded_at": row[2], "audio_seconds": row[3]}

    def next_deferred(self):
        """Найстаріший запис «очікує розпізнавання»: (id, pcm int16) або None."""
        while True:
            with self.connect() as db:
                row = db.execute("SELECT id FROM recordings WHERE status='deferred' ORDER BY created LIMIT 1").fetchone()
            if row is None:
                return None
            record_id = row[0]
            try:
                with wave.open(str(self.root / (record_id + ".wav")), "rb") as wav:
                    pcm = wav.readframes(wav.getnframes())
                if pcm:
                    return record_id, pcm
            except (OSError, wave.Error, EOFError):
                pass
            self.finish_deferred(record_id, {"status": "error"})

    def finish_deferred(self, record_id, trace):
        """Текст і стан розпізнавання — у той самий запис (час запису й звук не змінюються)."""
        with self.connect() as db:
            row = db.execute("SELECT data FROM recordings WHERE id=? AND status='deferred'", (record_id,)).fetchone()
            if row is None:
                return
            data = json.loads(row[0])
            data.update(json_values(dict(trace)))
            data["deferred"] = True   # розпізнано пізніше, у Telegram не надсилалось
            data.setdefault("status", "error")
            if data["status"] == "deferred":
                data["status"] = "error"
            db.execute("UPDATE recordings SET status=?, data=? WHERE id=?",
                       (data["status"], json.dumps(data, ensure_ascii=False, allow_nan=False), record_id))
        self.prune()

    def prune_snapshot(self, db, now):
        """Єдиний readonly-план для очищення та прогнозу сховища."""
        records = db.execute(f"SELECT id,created,bytes,reference IS NOT NULL OR status='deferred', {PRUNE_TIER_SQL},status FROM recordings").fetchall()
        rows = [tuple(row[:5]) for row in records]
        deadlines = {rid: created + min(self.retention_days * 86400, self.low_rms_retention_seconds)
                     if status == 'low_rms' else created + self.retention_days * 86400
                     for rid, created, _, protected, _, status in records if not protected}
        expired = {rid for rid, deadline in deadlines.items() if deadline <= now}
        plan = plan_prune(rows, cutoff=now-self.retention_days*86400, max_bytes=self.max_bytes, expired_ids=expired)
        return rows, deadlines, plan

    def prune(self):
        removed = []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            _, _, plan = self.prune_snapshot(db, time.time())
            for record_id, _, _ in plan:
                if db.execute("DELETE FROM recordings WHERE id=? AND reference IS NULL AND status<>'deferred'", (record_id,)).rowcount:
                    removed.append(record_id)
        # Лише після commit: rollback не має лишити рядки без WAV.
        for record_id in removed:
            (self.root / (record_id + ".wav")).unlink(missing_ok=True)

    @staticmethod
    def decode(row, *, include_number_match=True):
        result = dict(row)
        result["data"] = json.loads(result["data"])
        if result["reference"] is not None:
            metric = scores if include_number_match else error_rates
            result["quality"] = {stage: metric(result["reference"], result["data"].get(stage, ""))
                                 for stage in ("raw_text", "final_text")}
        result["role_quality"] = {}
        for role in ("recipient", "sender"):
            reference = result[f"reference_{role}"]
            predicted = result["data"].get(f"predicted_{role}")
            result["role_quality"][role] = {
                "reference": reference, "predicted": predicted,
                "match": (metric_words(reference) == metric_words(predicted)) if reference is not None and predicted is not None else None,
            }
        return result

    def view_counts(self, since=None, until=None):
        """Скільки записів у кожному виді за період [``since``, ``until``) — unix-час; без меж — весь архів."""
        period, params = ["1"], []
        if since:
            period.append("created >= ?"); params.append(since)
        if until:
            period.append("created < ?"); params.append(until)
        names = [name for name in VIEWS if name not in _TIME_COLUMN]
        sums = ", ".join(f"COALESCE(SUM(CASE WHEN ({_REVIEW_SQL[VIEWS[name][0]]}) AND ({VIEWS[name][1]}) THEN 1 ELSE 0 END),0)"
                         for name in names)
        with self.connect() as db:
            row = db.execute(f"SELECT {sums} FROM recordings WHERE {' AND '.join(period)}", params).fetchone()
            counts = dict(zip(names, row))
            for name, column in _TIME_COLUMN.items():   # період цих видів — за своїм часом
                review, condition = VIEWS[name]
                bounds = ([f"{column} >= ?"] if since else []) + ([f"{column} < ?"] if until else [])
                counts[name] = db.execute(f"SELECT COUNT(*) FROM recordings WHERE ({_REVIEW_SQL[review]}) AND ({condition})"
                                          + "".join(f" AND {b}" for b in bounds), params).fetchone()[0]
        return {name: counts[name] for name in VIEWS}

    def listing(self, offset=0, limit=25, *, view="all", search="", edits=None, since=None, until=None, order="new", selected_ids=None, selection_terms=None):
        """order="doubtful" — спершу записи, у яких Whisper найменш упевнений (найімовірніше треба правити)."""
        review, condition = VIEWS[view]
        reviewed = _REVIEW_SQL[review]
        params = ()
        if search.strip():
            reviewed, (condition, params) = "1", search_condition(search)
        where = f"({reviewed}) AND ({condition})"
        if selected_ids is not None:
            where += ' AND id IN (SELECT value FROM json_each(?))'
            from shared.mention_selection import SPEECH_FILTER
            where += f" AND {SPEECH_FILTER}"
            params = (*params, json.dumps(selected_ids))
        if edits == "miniapp":
            where += " AND reference_source='miniapp'"
        elif edits is not None:
            if not search.strip():
                where, params = f"({reviewed})", ()
            where += " AND json_extract(data,'$.fix_id') IN (SELECT value FROM json_each(?))"
            params = (*params, json.dumps(sorted(set(edits))))
        moment = _TIME_COLUMN.get(view, "created")
        if since is not None:
            where += f" AND {moment} >= ?"
            params = (*params, float(since))
        if until is not None:
            where += f" AND {moment} < ?"
            params = (*params, float(until))
        with self.connect() as db:
            db.execute("BEGIN")
            if selection_terms is not None:
                from shared.mention_selection import register_matcher
                register_matcher(db, selection_terms)
                where += ' AND mention_matches(reference,data)'
            total = db.execute(f"SELECT COUNT(*) FROM recordings WHERE {where}", params).fetchone()[0]
            sort = f"COALESCE({CONFIDENCE_SQL}, -99) ASC, {moment} DESC, id DESC" if order == "doubtful" else f"{moment} {'ASC' if order == 'old' else 'DESC'}, id {'ASC' if order == 'old' else 'DESC'}"
            if order == 'unreviewed':
                sort = f'reference IS NOT NULL ASC, {moment} ASC, id ASC'
            rows = db.execute(f"SELECT * FROM recordings WHERE {where} ORDER BY {sort} LIMIT ? OFFSET ?",
                              (*params, limit, offset)).fetchall()
        return {"items": [self.decode(row) for row in rows], "total": total}

    def confidence_threshold(self, share=0.25):
        """Межа найменш упевнених (частка share) серед розміченого мовлення; None — замало розмітки."""
        with self.connect() as db:
            values = sorted(v for (v,) in db.execute(f"SELECT {CONFIDENCE_SQL} FROM recordings WHERE label='speech' "
                                                     "AND reference IS NOT NULL") if v is not None)
        return values[int(len(values) * share)] if len(values) >= 20 else None

    def get(self, record_id):
        if not ID.fullmatch(record_id):
            raise LookupError("Запис не знайдено")
        with self.connect() as db:
            row = db.execute("SELECT * FROM recordings WHERE id=?", (record_id,)).fetchone()
        if row is None:
            raise LookupError("Запис не знайдено")
        return self.decode(row)

    def labelled_speech(self):
        """Розмічене мовлення: правильний текст оператора й сирий текст Whisper."""
        with self.connect() as db:
            rows = db.execute("SELECT id, reference, data FROM recordings "
                              "WHERE reference IS NOT NULL AND label IN ('speech','unclear')").fetchall()
        return [{"id": row["id"], "reference": row["reference"],
                 "raw_text": json.loads(row["data"]).get("raw_text", "")} for row in rows]

    def recent(self, limit=15, skip=("low_rms", "vad_short")):
        """Останні записи для стрічки «Ефір зараз»; тихі й закороткі лише підраховуються."""
        marks = ",".join("?" * len(skip))
        with self.connect() as db:
            rows = db.execute(f"SELECT id, created, status, label, reference, data FROM recordings "
                              f"WHERE status NOT IN ({marks}) ORDER BY created DESC LIMIT ?", (*skip, limit)).fetchall()
            since = rows[-1]["created"] if rows else time.time() - 3600
            skipped = db.execute(f"SELECT COUNT(*) FROM recordings WHERE status IN ({marks}) AND created >= ?",
                                 (*skip, since)).fetchone()[0]
        items = []
        for row in rows:
            d = json.loads(row["data"])
            items.append({"id": row["id"], "created": row["created"], "status": row["status"], "label": row["label"],
                          "reference": row["reference"], "raw_text": d.get("raw_text") or "",
                          "final_text": d.get("final_text") or "", "rejected_text": d.get("rejected_text") or "",
                          "fix_id": d.get("fix_id"), "duration_s": (d.get("signal") or {}).get("duration_s")
                          or d.get("audio_duration_s"), "rms_dbfs": (d.get("signal") or {}).get("rms_dbfs")})
        return {"items": items, "skipped_quiet": skipped}

    def by_status(self, status, limit=15, *, unreviewed=False):
        """Останні записи з цим статусом (відкинуті програмою) для швидкої перевірки.

        ``unreviewed`` — лише ще не розмічені: розмічене зникає зі списку перевірки.
        """
        with self.connect() as db:
            rows = db.execute("SELECT id, created, label, reference, revision, data FROM recordings "
                              f"WHERE status=?{' AND reference IS NULL' if unreviewed else ''} "
                              "ORDER BY created DESC LIMIT ?", (status, limit)).fetchall()
        items = []
        for row in rows:
            d = json.loads(row["data"])
            items.append({"id": row["id"], "created": row["created"], "label": row["label"], "revision": row["revision"],
                          "reviewed": row["reference"] is not None,
                          "duration_s": (d.get("signal") or {}).get("duration_s") or d.get("audio_duration_s"),
                          })
        return items

    def count_status(self, status, *, unreviewed=False):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM recordings WHERE status=?"
                              f"{' AND reference IS NULL' if unreviewed else ''}", (status,)).fetchone()[0]

    def quality_by_day(self, days=30):
        """Якість за еталонами оператора по днях запису: слова, номери, адресат.

        «Без правок» — фраза, де підсумковий текст збігся з еталоном слово в слово
        (регістр і розділові знаки не враховуються): головна мета — текст, що не
        потребує виправлення. «Пропущено» — мовлення, з якого тексту не вийшло зовсім.
        """
        import datetime
        cutoff = time.time() - days * 86400
        with self.connect() as db:
            rows = db.execute("SELECT * FROM recordings WHERE reference IS NOT NULL AND label='speech' AND created >= ? "
                              "ORDER BY created", (cutoff,)).fetchall()
        by_day = {}
        for row in map(self.decode, rows):
            day = datetime.datetime.fromtimestamp(row["created"]).strftime("%Y-%m-%d")
            item = by_day.setdefault(day, {"day": day, "records": 0, "words": 0, "raw_errors": 0, "final_errors": 0,
                                           "with_numbers": 0, "numbers_ok": 0, "roles": 0, "roles_ok": 0,
                                           "no_edits": 0, "missed": 0})
            q = row["quality"]
            item["records"] += 1
            item["no_edits"] += q["final_text"]["word_errors"] == 0
            item["missed"] += not (row["data"].get("final_text") or row["data"].get("raw_text") or "").strip()
            item["words"] += q["final_text"]["reference_words"]
            item["raw_errors"] += q["raw_text"]["word_errors"]
            item["final_errors"] += q["final_text"]["word_errors"]
            if re.search(r"\d", row["reference"] or ""):
                item["with_numbers"] += 1
                item["numbers_ok"] += bool(q["final_text"]["number_match"])
            match = row["role_quality"]["recipient"]["match"]
            if match is not None:
                item["roles"] += 1
                item["roles_ok"] += bool(match)
        result = []
        for item in by_day.values():
            words_ = item["words"] or None
            result.append({**item,
                           "no_edits_share": item["no_edits"] / item["records"],
                           "missed_share": item["missed"] / item["records"],
                           "wer_raw": item["raw_errors"] / words_ if words_ else None,
                           "wer_final": item["final_errors"] / words_ if words_ else None,
                           "numbers": item["numbers_ok"] / item["with_numbers"] if item["with_numbers"] else None,
                           "recipient": item["roles_ok"] / item["roles"] if item["roles"] else None})
        return result

    def reviewed_records(self):
        """Розмічені записи для перепровірки: еталон, мітка, ролі, зв’язок із подією."""
        with self.connect() as db:
            rows = db.execute("SELECT id, created, reviewed_at, label, reference, reference_recipient, reference_sender, "
                              "multiple_messages, json_extract(data,'$.fix_id') AS fix_id FROM recordings "
                              "WHERE reference IS NOT NULL ORDER BY reviewed_at DESC").fetchall()
        return [dict(row) for row in rows]

    def labelled_texts(self):
        """Усі розмічені записи: мітка, статус, текст Whisper і правильний текст."""
        with self.connect() as db:
            rows = db.execute("SELECT label, status, reference, data FROM recordings "
                              "WHERE reference IS NOT NULL").fetchall()
        return [{"label": row["label"], "status": row["status"], "reference": row["reference"],
                 "raw_text": json.loads(row["data"]).get("raw_text", "")} for row in rows]

    def audio(self, record_id):
        self.get(record_id)
        path = self.root / (record_id + ".wav")
        if path.is_symlink():
            raise LookupError("Аудіо недоступне")
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise LookupError("Аудіо недоступне") from None

    def restore(self, record_id, revision, state):
        """Повертає збережений раніше стан розмітки (для «Скасувати»); ревізія росте, як після правки."""
        self.get(record_id)
        multiple = state.get("multiple_messages")
        label = state.get("label")
        values = (state.get("reference"), "room" if label == "noise" else label, state.get("reviewed_at"), state.get("reference_recipient"),
                  state.get("reference_sender"), None if multiple is None else int(bool(multiple)), state.get("reference_source"))
        with self.connect() as db:
            changed = db.execute("UPDATE recordings SET reference=?, label=?, reviewed_at=?, reference_recipient=?, reference_sender=?, "
                                 "multiple_messages=?, reference_source=?, revision=revision+1 WHERE id=? AND revision=?",
                                 (*values, record_id, revision)).rowcount
            if not changed:
                raise ValueError("Запис змінено в іншому вікні. Оновіть сторінку.")
            from shared.archive_telegram_recall import stage
            stage(db, record_id)
        return self.get(record_id)

    def review(self, record_id, reference, label, revision, *,
               reference_recipient=UNSET, reference_sender=UNSET, multiple_messages=UNSET):
        if label == "noise":
            label = "room"
        self.get(record_id)
        with self.connect() as db:
            fields = ["reference=?", "label=?", "revision=revision+1", "reviewed_at=?", "reference_source=NULL"]
            values = [reference, label, time.time()]
            if label in NON_SPEECH:
                multiple_messages = None
            if multiple_messages is not UNSET:
                # Кілька передач в одному записі (злиття сегментів VAD): None — не відмічено.
                fields.append("multiple_messages=?")
                values.append(None if multiple_messages is None else int(bool(multiple_messages)))
            for name, value in (("reference_recipient", reference_recipient), ("reference_sender", reference_sender)):
                if label in NON_SPEECH:
                    value = ""
                if value is not UNSET:
                    fields.append(f"{name}=?")
                    values.append(value.strip() if isinstance(value, str) else None)
            changed = db.execute(f"UPDATE recordings SET {','.join(fields)} WHERE id=? AND revision=?",
                                 (*values, record_id, revision)).rowcount
            if not changed:
                raise ValueError("Запис змінено в іншому вікні. Оновіть сторінку.")
            from shared.archive_telegram_recall import stage
            stage(db, record_id)
        return self.get(record_id)

    def label_from_correction(self, fix_id, reference):
        """Правка з Mini App стає еталоном запису, з якого вийшло це повідомлення.

        Розмітку оператора в панелі не змінює; попередню правку з Mini App
        замінює новішою. Повертає ID змінених записів.
        """
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            ids = [row[0] for row in db.execute(
                "SELECT id FROM recordings WHERE json_extract(data,'$.fix_id')=? "
                "AND (label IS NULL OR reference_source='miniapp')", (fix_id,))]
            for record_id in ids:
                db.execute("UPDATE recordings SET reference=?, label='speech', reference_source='miniapp', "
                           "revision=revision+1, reviewed_at=? WHERE id=?", (reference, time.time(), record_id))
        return ids

    def summary(self):
        with self.connect() as db:
            statuses = dict(db.execute("SELECT status,COUNT(*) FROM recordings GROUP BY status").fetchall())
            rows = db.execute("SELECT * FROM recordings WHERE reference IS NOT NULL").fetchall()
            size = db.execute("SELECT COALESCE(SUM(bytes),0) FROM recordings").fetchone()[0]
        quality = {}
        # Зведення не використовує number_match; його нормалізація дорожча за WER/CER.
        decoded = [self.decode(row, include_number_match=False) for row in rows]
        day_start = _day_start()
        # WER лише сьогоднішнього ефіру (за днем запису): видно дію свіжих правил, а не всю історію.
        today_speech = [r for r in decoded if r["label"] == "speech" and r["created"] >= day_start]
        quality_today = {}
        for stage in ("raw_text", "final_text"):
            count = sum(r["quality"][stage]["reference_words"] for r in today_speech)
            errors = sum(r["quality"][stage]["word_errors"] for r in today_speech)
            quality_today[stage] = {"wer": errors / count if count else None, "reference_words": count}
        for stage in ("raw_text", "final_text"):
            speech = [r for r in decoded if r["label"] == "speech"]
            errors = sum(r["quality"][stage]["word_errors"] for r in speech)
            count = sum(r["quality"][stage]["reference_words"] for r in speech)
            chars = sum(r["quality"][stage]["reference_chars"] for r in speech)
            char_errors = sum(r["quality"][stage]["char_errors"] for r in speech)
            quality[stage] = {"cer": char_errors / chars if chars else None, "wer": errors / count if count else None, "reference_words": count,
                              "word_errors": errors, "reviewed_speech": len(speech)}
        roles = {}
        for role in ("recipient", "sender"):
            matches = [row["role_quality"][role]["match"] for row in decoded
                       if row["label"] in ("speech", "unclear") and row["role_quality"][role]["match"] is not None]
            roles[role] = {"evaluated": len(matches), "correct": sum(matches),
                           "accuracy": sum(matches) / len(matches) if matches else None}
        non_speech = [r["data"] for r in decoded if r["label"] == "room"]
        false_text = sum(bool((data.get("final_text") or "").strip()) for data in non_speech)
        return {"roles": roles, "statuses": statuses, "reviewed": len(rows), "bytes": size, "quality": quality,
                "quality_today": quality_today,
                "retention_days": self.retention_days, "max_bytes": self.max_bytes,
                "low_rms_retention_seconds": self.low_rms_retention_seconds,
                "reviewed_protected": True,
                "missed_speech": sum(r["label"] == "speech" and not r["data"].get("raw_text") for r in decoded),
                "raw_false_text": sum(bool((data.get("raw_text") or "").strip()) for data in non_speech),
                "false_text": false_text,
                "room": len(non_speech),
                "room_false_text": false_text,
                "multiple_messages": sum(r.get("multiple_messages") == 1 for r in decoded),
                "speech_reviewed": sum(r["label"] in ("speech", "unclear") for r in decoded),
                # Головна мета — текст без правок: підсумок збігся з еталоном слово в слово.
                "no_edits": sum(r["label"] == "speech" and r["quality"]["final_text"]["word_errors"] == 0 for r in decoded),
                "reviewed_today": sum((r.get("reviewed_at") or 0) >= day_start for r in decoded),
                # Те саме лише для сьогоднішнього ефіру: видно дію свіжих налаштувань, а не всю історію.
                "speech_today": sum(r["label"] == "speech" and r["created"] >= day_start for r in decoded),
                "no_edits_today": sum(r["label"] == "speech" and r["created"] >= day_start
                                      and r["quality"]["final_text"]["word_errors"] == 0 for r in decoded)}


def _day_start():
    """Початок сьогоднішньої доби за місцевим часом."""
    now = time.localtime()
    return time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))


def label_archive_from_correction(db_path, fix_id, original, corrected):
    """Переносить правку з Mini App в архів поруч із базою подій, якщо архів є.

    Правка лише регістру чи пунктуації (у т. ч. збереження без змін) не є
    перевіреним еталоном і не переноситься.
    """
    from shared.callsigns import basic_normalize
    if basic_normalize(original or "") == basic_normalize(corrected):
        return []
    root = place(root_of(db_path), ".local-recordings")
    if not (root / "index.sqlite3").is_file():
        return []
    return RecordingStore(root).label_from_correction(fix_id, corrected)


class RecordingArchive:
    """Bounded asynchronous writer: disk failures never stop recognition."""
    def __init__(self, store, settings, log):
        self.store, self.settings, self.log = store, settings, log
        self.pending = queue.Queue(maxsize=64)
        self.closed = False
        self.thread = threading.Thread(target=self._run, name="recording-writer", daemon=True)
        self.thread.start()

    def submit(self, pcm, sr, data):
        from shared.diagnostics import runtime
        try:
            if self.closed:
                raise queue.Full
            self.pending.put_nowait((bytes(pcm), sr, dict(data, captured_at=data.get("captured_at", time.time()), settings=self.settings)))
        except queue.Full:
            runtime.count("recordings.dropped")
            if data.get("status") == "deferred":
                runtime.count("recordings.capture.dropped")

    def vad_short(self, pcm, sr, speech_ms):
        self.submit(pcm, sr, {"status": "vad_short", "speech_ms": speech_ms})

    def _run(self):
        from shared.diagnostics import runtime
        while True:
            try:
                item = self.pending.get(timeout=60)
            except queue.Empty:
                # Пауза/тиша не повинна зупиняти погодинну ротацію.
                try:
                    self.store.prune()
                except Exception:
                    runtime.count('recordings.prune_error')
                    self.log.exception('Не вдалося очистити прострочені аудіозаписи')
                continue
            try:
                if item is None:
                    return
                for attempt in range(3):
                    try:
                        self.store.save(*item)
                        break
                    except sqlite3.OperationalError as exc:
                        code = getattr(exc, "sqlite_errorcode", 0) or 0
                        busy = code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or str(exc) in (
                            "database is locked", "database table is locked")
                        if not busy or attempt == 2:
                            raise
                        runtime.count("recordings.write_retries")
                        self.log.warning("Індекс аудіо зайнятий; повтор запису %s/3", attempt + 2)
                        time.sleep(.25 * (attempt + 1))
                runtime.count("recordings.saved")
                if item[2].get("status") == "deferred":
                    runtime.count("recordings.capture.saved")
            except Exception:
                runtime.count("recordings.write_error")
                if item is not None and item[2].get("status") == "deferred":
                    runtime.count("recordings.capture.write_error")
                self.log.exception("Не вдалося зберегти аудіозапис для перевірки")
            finally:
                self.pending.task_done()

    def close(self):
        self.closed = True
        try:
            self.pending.put(None, timeout=5)
        except queue.Full:
            return
        self.thread.join(timeout=10)
