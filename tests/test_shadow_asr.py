import json
import sqlite3
import wave
from contextlib import closing

from server.shadow_asr import code_prompt, completed_outputs, enqueue, open_results, recognize_next, summary
from shared import daily_codes


def test_shadow_records_late_arrivals_once_and_reads_current_labels(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    source_path = archive / "index.sqlite3"
    first, late, stale, missing = [char * 32 for char in "abcd"]

    def write_audio(ident):
        with wave.open(str(archive / (ident + ".wav")), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            f.writeframes(bytes(32000))

    write_audio(first)
    write_audio(late)
    path = tmp_path / "shadow.sqlite3"
    with closing(sqlite3.connect(source_path)) as source, closing(open_results(path, 1000)) as target:
        with source:
            source.execute("""CREATE TABLE recordings
                              (id TEXT, created REAL, status TEXT, data TEXT, reference TEXT, label TEXT)""")
            source.execute("INSERT INTO recordings VALUES (?,999,'ready',?,NULL,NULL)",
                           (first, json.dumps({"final_text": "синтетика"})))
        enqueue(archive, target, 1000)
        assert recognize_next(archive, target, lambda *_: ("Синтетика", "Синтетика"), lambda: 1001)

        with source:
            source.execute("INSERT INTO recordings VALUES (?,997,'ready','{}',NULL,NULL)", (late,))
            source.execute("INSERT INTO recordings VALUES (?,710,'ready','{}',NULL,NULL)", (stale,))
            source.execute("INSERT INTO recordings VALUES (?,1000,'ready','{}',NULL,NULL)", (missing,))
            source.execute("UPDATE recordings SET reference='синтетика',label='speech' WHERE id=?", (first,))
            source.execute("UPDATE recordings SET reference='',label='room' WHERE id=?", (late,))
        enqueue(archive, target, 1015)
        assert recognize_next(archive, target, lambda *_: ("Зайве", "Зайве"), lambda: 1016)
        assert recognize_next(archive, target, lambda *_: ("", ""), lambda: 1016)
        assert not recognize_next(archive, target, lambda *_: ("", ""))
        enqueue(archive, target, 1016)
        assert not recognize_next(archive, target, lambda *_: ("", ""))

    stats = summary(archive, path)
    assert stats["clips"] == {"done": 2, "expired": 1, "missing": 1}
    assert stats["reviewed"]["tiny_exact"] == stats["reviewed"]["mac_exact"] == 1
    assert stats["reviewed"]["tiny_false"] == 1
    assert stats["reviewed"]["mac_false"] == 0
    assert stats["median_archive_delay_s"] == 9.5
    assert set(completed_outputs(path, [first, stale, missing])) == {first}
    assert completed_outputs(path, [late])[late]["text"] == "Зайве"


def test_prompt_uses_codes_of_capture_day_and_scores_are_stored(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    ident = "e" * 32
    with wave.open(str(archive / (ident + ".wav")), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        f.writeframes(bytes(32000))
    codes_db = tmp_path / "radio.sqlite3"
    day = daily_codes.local_day(1000)
    with closing(sqlite3.connect(codes_db)) as db, db:
        daily_codes.ensure_table(db)
        db.execute("INSERT INTO daily_codes VALUES (?,?,1)", (day, json.dumps(["11 22", "33 44"])))
        db.execute("INSERT INTO daily_codes VALUES ('permanent',?,1)", (json.dumps(["55 66"]),))
    prompt_for = code_prompt(codes_db)
    assert prompt_for(1000) == "11 22, 33 44"
    assert code_prompt(tmp_path / "absent.sqlite3")(1000) is None
    seen = []

    def recognize(audio, prompt):
        seen.append(prompt)
        return "Текст", "Текст", [{"avg_logprob": -0.1, "no_speech_prob": 0.0, "compression_ratio": 1.0}]

    path = tmp_path / "shadow.sqlite3"
    with closing(sqlite3.connect(archive / "index.sqlite3")) as source, closing(open_results(path, 1000)) as target:
        with source:
            source.execute("CREATE TABLE recordings (id TEXT, created REAL)")
            source.execute("INSERT INTO recordings VALUES (?,1000)", (ident,))
        enqueue(archive, target, 1000)
        assert recognize_next(archive, target, recognize, lambda: 1001, prompt_for)
        row = target.execute("SELECT segments, prompted FROM clips WHERE id=?", (ident,)).fetchone()
    assert seen == ["11 22, 33 44"]
    assert json.loads(row["segments"])[0]["no_speech_prob"] == 0.0 and row["prompted"] == 1


def test_old_results_database_gains_score_columns(tmp_path):
    path = tmp_path / "shadow.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE clips (id TEXT PRIMARY KEY, captured_at REAL NOT NULL, seen_at REAL NOT NULL,
            finished_at REAL, audio_s REAL, inference_s REAL, status TEXT NOT NULL DEFAULT 'pending',
            raw_text TEXT, text TEXT)""")
    with closing(open_results(path, 1000)) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(clips)")}
    assert {"segments", "prompted"} <= columns
