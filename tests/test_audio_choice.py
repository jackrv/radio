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
