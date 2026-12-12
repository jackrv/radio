"""Перевірка калібрування PTT і безперервного руху смуг із синтетичними рівнями."""

import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(not shutil.which("swiftc"), reason="немає swiftc")
def test_ptt_calibration(tmp_path):
    binary = tmp_path / "check"
    subprocess.run(
        [
            "swiftc", "-parse-as-library", "-o", str(binary),
            str(ROOT / "apps/ios/Radio345/Sources/PTTCalibration.swift"),
            str(ROOT / "apps/ios/Radio345/Sources/ScrollingWaveform.swift"),
            str(ROOT / "tests/ios_ptt_calibration_check.swift"),
        ],
        check=True,
        timeout=300,
    )
    subprocess.run([str(binary)], check=True, timeout=60)
