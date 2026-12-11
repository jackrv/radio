"""Вибір звуку: файл пристрою, з перевіркою."""
import json
from types import SimpleNamespace

import pytest

from server import devices as d
from shared import audio_choice as a
from shared.paths import place

VALUES = {"RADIO_INPUT_DEVICE": "USB", "RADIO_OUTPUT_DEVICE": ""}


@pytest.mark.parametrize("bad", ["{", "[]", '{"values": 1, "revision": 1}', '{"values": {"RADIO_INPUT_DEVICE": "a\\nb"}, "revision": 1}',
                                 '{"values": {}, "revision": "1"}'])
def test_damaged_file_means_defaults(tmp_path, bad):
    (place(tmp_path, a.NAME)).write_text(bad)
    target = SimpleNamespace()
    a.apply(tmp_path, target)
    assert vars(target) == {} and a.read(tmp_path)["revision"] == 0


def test_env_file_is_reported_as_override(tmp_path, monkeypatch):
    monkeypatch.delenv("RADIO_INPUT_DEVICE", raising=False)
    (tmp_path / ".env").write_text("RADIO_INPUT_DEVICE=USB\n")
    assert a.read(tmp_path)["env_override"] == ["RADIO_INPUT_DEVICE"]


def test_panel_saves_only_its_own_device(tmp_path):
    state = d.ThisMac("x", tmp_path)
    assert state.save_audio("mac", VALUES, 0)["revision"] == 1
    with pytest.raises(a.Conflict):
        state.save_audio("mac", VALUES, 0)
    with pytest.raises(ValueError):
        state.save_audio("mac", {**VALUES, "RADIO_INPUT_DEVICE": "a\nb"}, 1)
    with pytest.raises(d.Refused):
        state.save_audio("pi", VALUES, 1)


def test_command_line_reads_and_writes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(a, "ROOT", tmp_path)
    assert a.main(["write", json.dumps({"values": VALUES, "revision": 0})]) == 0
    assert json.loads((place(tmp_path, a.NAME)).read_text())["revision"] == 1
    a.main(["write", json.dumps({"values": VALUES, "revision": 0})])
    assert "conflict" in json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert a.main(["x"]) == 2
