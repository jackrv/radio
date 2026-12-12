"""Вибір звуку: у базі, як решта налаштувань; вузол отримує його через control.json."""
import json

import pytest

from server import devices as d
from shared import audio_choice as a
from shared.paths import place

VALUES = {"RADIO_INPUT_DEVICE": "USB  Audio (hw:2,0)", "RADIO_OUTPUT_DEVICE": ""}


def test_panel_saves_only_its_own_device_and_tells_the_node(tmp_path, monkeypatch):
    monkeypatch.setenv("RADIO_NODE_DIR", str(tmp_path / "node"))
    state = d.ThisMac("x", tmp_path)
    saved = state.save_audio("mac", VALUES, 0)
    assert saved["values"] == VALUES, "назву пристрою збережено як є, з пробілами"
    with pytest.raises(a.Conflict):
        state.save_audio("mac", VALUES, 0)
    with pytest.raises(ValueError):
        state.save_audio("mac", {**VALUES, "RADIO_INPUT_DEVICE": "a\nb"}, saved["revision"])
    with pytest.raises(d.Refused):
        state.save_audio("pi", VALUES, saved["revision"])
    state.save_highpass("mac", True)
    control = json.loads((tmp_path / "node" / "control.json").read_text())
    assert control["RADIO_INPUT_DEVICE"] == VALUES["RADIO_INPUT_DEVICE"] and control["RADIO_HIGHPASS"] is True
    assert a.highpass(tmp_path) is True


def test_old_audio_file_and_env_move_into_the_database(tmp_path):
    from shared.env_migration import migrate
    from shared.event_store import init_db
    db = place(tmp_path, "events.db")
    init_db(db)
    legacy = place(tmp_path, a.LEGACY_FILE)
    legacy.write_text(json.dumps({"values": {"RADIO_INPUT_DEVICE": "Card A", "RADIO_OUTPUT_DEVICE": "null"},
                                  "revision": 3, "highpass": True}))
    (tmp_path / ".env").write_text("RADIO_INPUT_DEVICE=Card B\nRADIO_PTT=gpio:17\n")
    moved = migrate(tmp_path, db)
    assert set(moved) == {"RADIO_INPUT_DEVICE", "RADIO_OUTPUT_DEVICE", "RADIO_HIGHPASS", "RADIO_PTT"}
    values = a.read(tmp_path)["values"]
    assert values == {"RADIO_INPUT_DEVICE": "Card B", "RADIO_OUTPUT_DEVICE": "null"}, ".env був важливіший за файл"
    assert a.highpass(tmp_path) is True and not legacy.exists()
