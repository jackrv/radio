"""Крок «Модель» майстра: тека whisper-tiny з браузера, перевірка й заміна з копією попередньої."""
import json

import pytest

from shared import model_import as m
from tests.test_miniapp_management import setup  # noqa: F401  (фікстура тимчасової бази)


def fill(folder, version="v9"):
    (folder / "model.bin").write_bytes(b"\0" * (m.MIN_MODEL_BYTES + 1))
    for name in ("config.json", "tokenizer.json", "vocabulary.json"):
        (folder / name).write_text(json.dumps({"x": 1}), encoding="utf-8")
    (folder / "VERSION").write_text(version + "\n", encoding="utf-8")


def test_apply_checks_set_keeps_previous_and_restarts_asr(tmp_path):
    model = tmp_path / "models" / "whisper-tiny"
    model.mkdir(parents=True)
    (model / "model.bin").write_bytes(b"old")
    fill(m.begin(model))
    calls = []
    result = m.apply(model, stop_units=lambda names: calls.append(("stop", names)) or ["asr"],
                     start_units=lambda names: calls.append(("start", names)))
    assert result == {"version": "v9", "previous": True}
    assert (model / "VERSION").read_text().strip() == "v9"
    assert (model.with_name("whisper-tiny.prev") / "model.bin").read_bytes() == b"old"
    assert not m.staging(model).exists()
    assert calls == [("stop", ["asr"]), ("start", ["asr"])]


def test_incomplete_or_foreign_files_are_refused(tmp_path):
    model = tmp_path / "whisper-tiny"
    folder = m.begin(model)
    (folder / "model.bin").write_bytes(b"\0" * (m.MIN_MODEL_BYTES + 1))
    with pytest.raises(m.ModelRefused, match="Бракує"):
        m.apply(model, stop_units=lambda n: [], start_units=lambda n: None)
    with pytest.raises(m.ModelRefused):
        m.target(model, "../events.db")
    fill(folder)
    (folder / "config.json").write_text("{", encoding="utf-8")
    with pytest.raises(m.ModelRefused, match="config.json"):
        m.check(folder)
    assert not model.exists(), "невдала перевірка нічого не міняє"


def test_wizard_uploads_model_files(setup, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import config
    import server.api.panel.setup as panel_setup
    from server.api.local_dashboard import create_dashboard
    from server.setup_status import model_step
    model = tmp_path / "models" / "whisper-tiny"
    monkeypatch.setattr(config, "TINY_MODEL_DIR", model)
    monkeypatch.setattr(panel_setup, "systemd_units", lambda: (lambda names: [], lambda names: None))
    assert model_step(model)["state"] == "todo"
    source = tmp_path / "src"
    source.mkdir()
    fill(source)
    origin, key = "http://127.0.0.1:8766", "x" * 43
    _, path = setup
    app = create_dashboard(path, key, diagnostics_path=tmp_path / "d.json", recordings_dir=tmp_path / "r")
    with TestClient(app, base_url=origin, client=("127.0.0.1", 12345)) as client:
        headers = {"Origin": origin}
        assert client.post("/session", json={"token": key}, headers=headers).status_code == 204
        assert client.post("/api/setup/model/begin", headers=headers).status_code == 204
        assert client.post("/api/setup/model/file/events.db", content=b"x", headers=headers).status_code == 422
        for file in source.iterdir():
            assert client.post(f"/api/setup/model/file/{file.name}", content=file.read_bytes(), headers=headers).status_code == 204
        done = client.post("/api/setup/model/apply", headers=headers)
    assert done.status_code == 200 and done.json()["version"] == "v9"
    assert model_step(model) == {"id": "model", "title": "Модель", "state": "done", "summary": "whisper-tiny v9",
                                 "details": {"version": "v9"}}


def test_stock_model_has_txt_vocabulary_and_asks_for_own(tmp_path):
    from server.setup_status import model_step
    folder = m.begin(tmp_path / "whisper-tiny")
    fill(folder, version="stock")
    (folder / "vocabulary.json").rename(folder / "vocabulary.txt")
    assert m.check(folder) == "stock"
    assert model_step(folder)["state"] == "todo"
