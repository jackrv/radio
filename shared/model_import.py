"""Перенесення моделі розпізнавання (тека whisper-tiny) з браузера: крок «Модель» майстра.

Модель навчена на ефірі власника, тож не входить ні в git, ні в образ Pi. Файли приходять по одному
в сусідню теку «whisper-tiny.upload»; застосування перевіряє набір, зберігає попередню модель
як «whisper-tiny.prev» і перезапускає розпізнавання.
"""
import json
import shutil
from pathlib import Path

FILES = ("model.bin", "config.json", "tokenizer.json", "vocabulary.json", "vocabulary.txt", "preprocessor_config.json", "VERSION")
REQUIRED = ("model.bin", "config.json", "tokenizer.json")
VOCABULARY = ("vocabulary.json", "vocabulary.txt")   # донавчена — .json, стандартна faster-whisper — .txt
MAX_FILE_BYTES = 1024 ** 3
MIN_MODEL_BYTES = 1024 ** 2


class ModelRefused(ValueError):
    pass


def staging(model_dir) -> Path:
    model_dir = Path(model_dir)
    return model_dir.with_name(model_dir.name + ".upload")


def begin(model_dir):
    """Порожня тека для нового завантаження (рештки попереднього — геть)."""
    folder = staging(model_dir)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, mode=0o700)
    return folder


def target(model_dir, name) -> Path:
    if name not in FILES:
        raise ModelRefused(f"«{name}» — не файл моделі; потрібні: {', '.join(REQUIRED)}")
    folder = staging(model_dir)
    if not folder.is_dir():
        raise ModelRefused("Завантаження не розпочато")
    return folder / name


def check(folder) -> str:
    """Помилка — ModelRefused; інакше версія з VERSION (чи порожньо)."""
    folder = Path(folder)
    missing = [name for name in REQUIRED if not (folder / name).is_file()]
    if not any((folder / name).is_file() for name in VOCABULARY):
        missing.append("vocabulary.json")
    if missing:
        raise ModelRefused(f"Бракує файлів: {', '.join(missing)}. Оберіть усю теку whisper-tiny")
    if (folder / "model.bin").stat().st_size < MIN_MODEL_BYTES:
        raise ModelRefused("model.bin замалий — це не модель")
    for name in ("config.json", "tokenizer.json", "vocabulary.json"):
        if name == "vocabulary.json" and not (folder / name).is_file():
            continue
        try:
            json.loads((folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ModelRefused(f"{name} пошкоджено") from None
    version = folder / "VERSION"
    return version.read_text(encoding="utf-8").strip() if version.is_file() else ""


def apply(model_dir, *, stop_units, start_units):
    """Перевірити завантажене й поставити замість чинної моделі; розпізнавання — перезапуск."""
    model_dir = Path(model_dir)
    folder = staging(model_dir)
    version = check(folder)
    previous = model_dir.with_name(model_dir.name + ".prev")
    stopped = stop_units(["asr"])
    try:
        kept = model_dir.is_dir()
        if kept:
            shutil.rmtree(previous, ignore_errors=True)
            model_dir.rename(previous)
        folder.rename(model_dir)
    finally:
        start_units(stopped or ["asr"])
    return {"version": version, "previous": kept}
