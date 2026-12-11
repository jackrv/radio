import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

from server import tiny_recognizer as tr
from shared import daily_codes


def test_trim_loop_keeps_first_copy_and_allows_doubles():
    assert tr.trim_loop("Вишня 0 42, Вишня 0 42, я Клен 700") == "Вишня 0 42, Вишня 0 42, я Клен 700"
    assert tr.trim_loop("Дуб 24 24, Граб 24 24, Граб 24 24, Граб 24 24, Граб 24") == "Дуб 24 24, Граб 24 24"
    assert tr.trim_loop("так так так так") == "так"


class FakeModel:
    def __init__(self, text, ratio):
        self.calls, self.text, self.ratio = [], text, ratio

    def transcribe(self, audio, **options):
        self.calls.append(options)
        return iter([SimpleNamespace(start=0.0, end=1.0, text=self.text, avg_logprob=-0.1, no_speech_prob=0.0,
                                     compression_ratio=self.ratio, temperature=0.0)]), None


def make(tmp_path, model):
    db = tmp_path / "radio.sqlite3"
    with closing(sqlite3.connect(db)) as conn, conn:
        daily_codes.ensure_table(conn)
        conn.execute("INSERT INTO daily_codes VALUES (?,?,1)", (daily_codes.local_day(1000), json.dumps(["11 22", "33 44"])))
    log = SimpleNamespace(info=lambda *a: None, warning=lambda *a: None)
    recognizer = tr.TinyRecognizer("model", "uk", 16000, "повна підказка Mac", log, db_path=db, clock=lambda: 1000)
    recognizer._model = model
    return recognizer


def test_prompt_is_day_codes_only_and_second_chance_has_none(tmp_path):
    model = FakeModel(" Текст", 1.2)
    recognizer = make(tmp_path, model)
    result = recognizer.transcribe("audio")
    assert model.calls[0]["initial_prompt"] == "11 22, 33 44"
    assert model.calls[0]["repetition_penalty"] == tr.REPETITION_PENALTY and model.calls[0]["temperature"] == 0.0
    assert result["text"] == "Текст" and result["prompted"]
    recognizer.transcribe("audio", prompt="")
    assert model.calls[1]["initial_prompt"] is None


def test_looped_segment_is_trimmed_and_survives_compression_filter(tmp_path):
    looped = "Дуб 24 24, " + "Граб 24 24, " * 12
    recognizer = make(tmp_path, FakeModel(looped, 9.0))
    result = recognizer.transcribe("audio")
    segment = result["segments"][0]
    assert segment["text"] == "Дуб 24 24, Граб 24 24" and segment["looped_text"] == looped
    assert recognizer.extract_text(result) == "Дуб 24 24, Граб 24 24"


def test_missing_codes_database_means_no_prompt(tmp_path):
    model = FakeModel(" Текст", 1.2)
    recognizer = make(tmp_path, model)
    recognizer.db_path = tmp_path / "absent.sqlite3"
    recognizer.transcribe("audio")
    assert model.calls[0]["initial_prompt"] is None


def test_build_recognizer_prefers_tiny_when_model_is_present(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from server import transcriber_factory
    from server.tiny_recognizer import model_label, tiny_model, whisper_model
    model = tmp_path / "whisper-tiny"
    model.mkdir()
    cfg = SimpleNamespace(LANGUAGE="uk", SR=16000, MODEL_REPO="mlx", DB_PATH=str(tmp_path / "e.db"),
                          TINY_MODEL_DIR=model, TINY_THREADS=2)
    monkeypatch.setenv("RADIO_ASR_URL", "http://127.0.0.1:9")
    log = SimpleNamespace(info=lambda *a: None, warning=lambda *a: None)
    assert tiny_model(cfg) is None and whisper_model(cfg) == ("mlx", "Mac")
    assert type(transcriber_factory.build_recognizer(cfg, "", log)).__name__ == "RemoteRecognizer"
    (model / "model.bin").write_bytes(b"x")
    recognizer = transcriber_factory.build_recognizer(cfg, "", log)
    assert type(recognizer).__name__ == "TinyRecognizer" and recognizer.db_path == cfg.DB_PATH
    assert model_label(model) == "whisper-tiny"
    (model / "VERSION").write_text("v5\n")
    assert model_label(model) == "whisper-tiny:v5" and whisper_model(cfg) == ("whisper-tiny:v5", "Pi")
