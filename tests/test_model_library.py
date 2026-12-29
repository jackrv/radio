"""Моделі розпізнавання: архів у бібліотеку, перемикання чинної, стандартна з образу, завантаження архівом."""
import io
import json
import tarfile
import zipfile

import pytest

from shared import model_library as m
from tests.test_miniapp_management import setup  # noqa: F401  (фікстура тимчасової бази)


def fill(folder, version="v9", vocabulary="vocabulary.json"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.bin").write_bytes(b"\0" * (m.MIN_MODEL_BYTES + 1))
    for name in ("config.json", "tokenizer.json", vocabulary):
        (folder / name).write_text(json.dumps({"x": 1}), encoding="utf-8")
    (folder / "VERSION").write_text(version + "\n", encoding="utf-8")
    return folder


def finder_zip(folder, out):
    """Як «Стиснути» у Finder: тека всередині й службові __MACOSX/._*."""
    with zipfile.ZipFile(out, "w") as z:
        for file in folder.iterdir():
            z.write(file, f"whisper-tiny/{file.name}")
            z.writestr(f"__MACOSX/whisper-tiny/._{file.name}", b"junk")
        z.writestr("whisper-tiny/.DS_Store", b"junk")
    return out


def units(calls):
    return {"stop_units": lambda names: calls.append(("stop", names)) or ["asr"],
            "start_units": lambda names: calls.append(("start", names))}


def test_archive_goes_to_library_then_switches_places_with_active(tmp_path):
    model, seed = tmp_path / "models" / "whisper-tiny", tmp_path / "seed"
    fill(model, "v5")
    added = m.add_archive(model, finder_zip(fill(tmp_path / "src", "v9"), tmp_path / "a.zip"))
    assert added["version"] == "v9" and not added["active"]
    assert sorted(p.name for p in m.path_of(model, added["id"], seed).iterdir()) == [
        "VERSION", "config.json", "model.bin", "tokenizer.json", "vocabulary.json"], "службове macOS не потрапляє"
    calls = []
    assert m.activate(model, added["id"], seed=seed, **units(calls)) == {"version": "v9"}
    assert calls == [("stop", ["asr"]), ("start", ["asr"])]
    listed = m.models(model, seed)
    assert [(e["version"], e["active"]) for e in listed] == [("v9", True), ("v5", False)]
    m.remove(model, listed[1]["id"])
    assert [e["version"] for e in m.models(model, seed)] == ["v9"]


def test_stock_seed_is_listed_once_and_not_kept_as_copy(tmp_path):
    model, seed = tmp_path / "whisper-tiny", fill(tmp_path / "seed", "stock", "vocabulary.txt")
    fill(model, "v5")
    assert [e["id"] for e in m.models(model, seed)] == ["active", "stock"]
    m.activate(model, "stock", seed=seed, **units([]))
    assert (seed / "model.bin").is_file(), "образ не чіпаємо"
    listed = m.models(model, seed)
    assert [(e["version"], e["active"]) for e in listed] == [("stock", True), ("v5", False)]
    m.activate(model, listed[1]["id"], seed=seed, **units([]))
    assert [e["version"] for e in m.models(model, seed)] == ["v5", "stock"], "копія стандартної зникла, лишився запис образу"
    with pytest.raises(m.ModelRefused):
        m.remove(model, "stock")


def test_bad_archives_are_refused_without_traces(tmp_path):
    model = tmp_path / "whisper-tiny"
    src = fill(tmp_path / "src")
    (src / "tokenizer.json").unlink()
    with pytest.raises(m.ModelRefused, match="tokenizer.json"):
        m.add_archive(model, finder_zip(src, tmp_path / "a.zip"))
    (tmp_path / "x.bin").write_bytes(b"not an archive")
    with pytest.raises(m.ModelRefused, match="архів"):
        m.add_archive(model, tmp_path / "x.bin")
    with tarfile.open(tmp_path / "evil.tgz", "w:gz") as t:
        data = b"x"
        info = tarfile.TarInfo("../../model.bin"); info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    with pytest.raises(m.ModelRefused):
        m.add_archive(model, tmp_path / "evil.tgz")
    assert not (tmp_path / "model.bin").exists() and m.models(model, tmp_path / "none") == []
    with pytest.raises(m.ModelRefused):
        m.path_of(model, "../whisper-tiny")


def test_old_prev_folder_joins_library(tmp_path):
    model = fill(tmp_path / "whisper-tiny", "v5")
    fill(tmp_path / "whisper-tiny.prev", "v4")
    assert [e["version"] for e in m.models(model, tmp_path / "none")] == ["v5", "v4"]


def test_panel_uploads_switches_and_downloads(setup, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import config
    import server.api.panel.setup as panel_setup
    from server.api.local_dashboard import create_dashboard
    from server.setup_status import model_step
    model = tmp_path / "models" / "whisper-tiny"
    monkeypatch.setattr(config, "TINY_MODEL_DIR", model)
    monkeypatch.setattr(m, "SEED", tmp_path / "none")
    monkeypatch.setattr(panel_setup, "systemd_units", lambda: (lambda names: [], lambda names: None))
    assert model_step(model)["state"] == "todo"
    archive = finder_zip(fill(tmp_path / "src"), tmp_path / "a.zip").read_bytes()
    origin, key = "http://127.0.0.1:8766", "x" * 43
    _, path = setup
    app = create_dashboard(path, key, diagnostics_path=tmp_path / "d.json", recordings_dir=tmp_path / "r")
    with TestClient(app, base_url=origin, client=("127.0.0.1", 12345)) as client:
        headers = {"Origin": origin}
        assert client.post("/session", json={"token": key}, headers=headers).status_code == 204
        assert client.post("/api/models", content=b"junk", headers=headers).status_code == 422
        added = client.post("/api/models", content=archive, headers=headers).json()
        assert client.post(f"/api/models/{added['id']}/activate", headers=headers).json() == {"version": "v9"}
        assert client.get("/api/models").json()["models"][0]["active"]
        download = client.get("/api/models/active/download")
        assert download.status_code == 200 and "whisper-tiny-v9.zip" in download.headers["content-disposition"]
        assert "whisper-tiny/model.bin" in zipfile.ZipFile(io.BytesIO(download.content)).namelist()
        assert not [p for p in m.library(model).iterdir() if p.name.startswith(".")], "тимчасові файли прибрано"
    assert model_step(model)["summary"] == "whisper-tiny v9"


def test_stock_model_counts_as_ready(tmp_path):
    from server.setup_status import model_step
    folder = fill(tmp_path / "whisper-tiny", "stock", "vocabulary.txt")
    assert m.check(folder) == "stock"
    assert model_step(folder)["state"] == "done"
