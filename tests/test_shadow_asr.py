import json
import sqlite3
import wave
from contextlib import closing

from server.shadow_asr import completed_outputs, enqueue, open_results, recognize_next, summary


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
        assert recognize_next(archive, target, lambda _: ("Синтетика", "Синтетика"), lambda: 1001)

        with source:
            source.execute("INSERT INTO recordings VALUES (?,997,'ready','{}',NULL,NULL)", (late,))
            source.execute("INSERT INTO recordings VALUES (?,710,'ready','{}',NULL,NULL)", (stale,))
            source.execute("INSERT INTO recordings VALUES (?,1000,'ready','{}',NULL,NULL)", (missing,))
            source.execute("UPDATE recordings SET reference='синтетика',label='speech' WHERE id=?", (first,))
            source.execute("UPDATE recordings SET reference='',label='room' WHERE id=?", (late,))
        enqueue(archive, target, 1015)
        assert recognize_next(archive, target, lambda _: ("Зайве", "Зайве"), lambda: 1016)
        assert recognize_next(archive, target, lambda _: ("", ""), lambda: 1016)
        assert not recognize_next(archive, target, lambda _: ("", ""))
        enqueue(archive, target, 1016)
        assert not recognize_next(archive, target, lambda _: ("", ""))

    stats = summary(archive, path)
    assert stats["clips"] == {"done": 2, "expired": 1, "missing": 1}
    assert stats["reviewed"]["tiny_exact"] == stats["reviewed"]["mac_exact"] == 1
    assert stats["reviewed"]["tiny_false"] == 1
    assert stats["reviewed"]["mac_false"] == 0
    assert stats["median_archive_delay_s"] == 9.5
    assert set(completed_outputs(path, [first, stale, missing])) == {first}
    assert completed_outputs(path, [late])[late]["text"] == "Зайве"
