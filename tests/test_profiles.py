"""Профілі пристроїв: повний набір файлів, без секретів, бот лише в домашніх профілях."""
import re
import os
import subprocess
import sys

import pytest

from tools import components, profiles

SPARSE = [n for n in profiles.names() if not profiles.load(n).get("full_checkout")]


def test_deleted_tracked_assets_do_not_enter_profile(tmp_path, monkeypatch):
    from types import SimpleNamespace
    (tmp_path / 'assets').mkdir()
    (tmp_path / 'assets/kept.js').write_text('')
    monkeypatch.setattr(profiles, 'ROOT', tmp_path)
    monkeypatch.setattr(profiles, 'load', lambda name: dict(processes=[], extra=['assets'], requirements='requirements.txt'))
    monkeypatch.setattr(components, 'graph', lambda: ({}, {}))
    monkeypatch.setattr(components, 'modules', lambda: {})
    monkeypatch.setattr(profiles.subprocess, 'run', lambda *a, **k: SimpleNamespace(stdout='assets/deleted.js\nassets/kept.js\n'))
    selected = profiles.files('test')
    assert 'assets/kept.js' in selected and 'assets/deleted.js' not in selected


@pytest.mark.parametrize("name", SPARSE)
def test_manifest_is_current_and_safe(name):
    assert profiles.manifest(name).read_text(encoding="utf-8") == profiles.render(name), \
        "Оновіть: .venv/bin/python -m tools.profiles --write"
    for path in profiles.files(name):
        assert (profiles.ROOT / path).is_file() or path.endswith(".files"), path
        assert not re.search(r"(^|/)\.env($|\.)|\.local-|\.(db|wav|log|sqlite3)$|^tests/|^apps/ios/", path), path


@pytest.mark.parametrize("name", profiles.names())
def test_profile_is_valid(name):
    data = profiles.load(name)
    assert (profiles.ROOT / data["requirements"]).is_file()
    assert "env" not in data and "required_env" not in data, "налаштування — у базі, не в профілі"


def test_every_profile_runs_the_same_stack():
    """Будь-який пристрій запускає той самий стек із ботом; другий бот зупиняє свою службу."""
    stacks = {n: [p for p in profiles.load(n)["processes"] if p != "lab"] for n in profiles.names()}
    assert all("bot" in v for v in stacks.values()) and len({tuple(v) for v in stacks.values()}) == 1


@pytest.mark.parametrize("name", SPARSE)
def test_sparse_checkout_imports_every_process(tmp_path, name):
    """Справжній набір файлів: копія лише зі списку має імпортувати всі вхідні модулі процесів."""
    for path in profiles.files(name):
        source, target = profiles.ROOT / path, tmp_path / path
        if source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
    entries = [m for p in profiles.load(name)["processes"] for m in components.PROCESSES[p][1]]
    # MLX заблоковано для Pi: там його немає.
    block = "import sys\n" + ("for n in ('mlx','mlx_whisper','mlx_lm'): sys.modules[n]=None\n" if name == "pi" else "")
    # Ліниві імпорти теж: усі модулі профілю мають завантажуватися.
    skip = set(profiles.load(name).get("exclude_modules", ())) | {"shared.correction"}
    inner, _ = components.graph()
    pruned = {m: t - skip for m, t in inner.items()}
    mods = sorted(m for m in components.closure(entries, pruned) - skip)
    code = block + "import importlib\n" + "".join(f"importlib.import_module({m!r})\n" for m in mods)
    done = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1",
                               # Linux CI: PortAudio з PulseAudio шукає сервер за цією змінною (import sounddevice).
                               **{k: os.environ[k] for k in ("PULSE_SERVER",) if k in os.environ}})
    assert done.returncode == 0, done.stderr[-600:]
