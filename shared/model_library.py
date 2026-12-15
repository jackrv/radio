"""Моделі розпізнавання на пристрої: чинна тека whisper-tiny, бібліотека інших і стандартна з образу.

Чинна модель лежить там, звідки її читає розпізнавання (config.TINY_MODEL_DIR). Інші — у сусідній
теці «whisper-tiny.library/<id>». Нова модель приходить одним архівом .zip чи .tar.gz (як його дає
«Стиснути» у Finder або кнопка «Завантажити» в панелі іншого пристрою) і лягає в бібліотеку;
«Увімкнути» міняє чинну з бібліотечною місцями й перезапускає розпізнавання.
"""
import json
import re
import shutil
import tarfile
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath

FILES = ("model.bin", "config.json", "tokenizer.json", "vocabulary.json", "vocabulary.txt", "preprocessor_config.json", "VERSION")
REQUIRED = ("model.bin", "config.json", "tokenizer.json")
VOCABULARY = ("vocabulary.json", "vocabulary.txt")   # донавчена — .json, стандартна faster-whisper — .txt
MAX_FILE_BYTES = 1024 ** 3
MIN_MODEL_BYTES = 1024 ** 2
STOCK = "stock"                                      # VERSION стандартної моделі з образу
SEED = Path("/usr/local/share/radio345/whisper-tiny")
ACTIVE = "active"
_ID = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")
_lock = threading.Lock()


class ModelRefused(ValueError):
    pass


def library(model_dir) -> Path:
    model_dir = Path(model_dir)
    return model_dir.with_name(model_dir.name + ".library")


def check(folder) -> str:
    """Помилка — ModelRefused; інакше версія з VERSION (чи порожньо)."""
    folder = Path(folder)
    missing = [name for name in REQUIRED if not (folder / name).is_file()]
    if not any((folder / name).is_file() for name in VOCABULARY):
        missing.append("vocabulary.json")
    if missing:
        raise ModelRefused(f"В архіві бракує файлів: {', '.join(missing)}. Стисніть усю теку whisper-tiny")
    if (folder / "model.bin").stat().st_size < MIN_MODEL_BYTES:
        raise ModelRefused("model.bin замалий — це не модель")
    for name in ("config.json", "tokenizer.json", "vocabulary.json"):
        if name == "vocabulary.json" and not (folder / name).is_file():
            continue
        try:
            json.loads((folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ModelRefused(f"{name} пошкоджено") from None
    return _version(folder)


def _version(folder):
    try:
        return (Path(folder) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _entry(folder, entry_id, active=False):
    version = _version(folder)
    files = [p for p in folder.iterdir() if p.is_file()]
    return {"id": entry_id, "version": version, "stock": version == STOCK, "active": active,
            "bytes": sum(p.stat().st_size for p in files),
            "added": int(max((p.stat().st_mtime for p in files), default=0))}


def _migrate(model_dir):
    """Колишня «whisper-tiny.prev» — звичайний запис бібліотеки."""
    prev = Path(model_dir).with_name(Path(model_dir).name + ".prev")
    if prev.is_dir():
        library(model_dir).mkdir(parents=True, exist_ok=True)
        prev.rename(_free_id(model_dir, _version(prev)))


def _free_id(model_dir, version):
    base = re.sub(r"[^a-z0-9.-]+", "-", (version or "model").lower()).strip("-.")[:40] or "model"
    base = f"{base}-{time.strftime('%Y%m%d')}"
    folder, n = library(model_dir) / base, 1
    while folder.exists():
        n += 1
        folder = library(model_dir) / f"{base}-{n}"
    return folder


def models(model_dir, seed=None):
    """Чинна, потім бібліотека (новіші вище), потім стандартна з образу, якщо її копії ніде немає."""
    seed = SEED if seed is None else seed
    model_dir = Path(model_dir)
    with _lock:
        _migrate(model_dir)
        out = [_entry(model_dir, ACTIVE, True)] if (model_dir / "model.bin").is_file() else []
        lib = library(model_dir)
        if lib.is_dir():
            out += sorted((_entry(p, p.name) for p in lib.iterdir() if p.is_dir() and _ID.fullmatch(p.name)
                           and (p / "model.bin").is_file()), key=lambda e: -e["added"])
    if (Path(seed) / "model.bin").is_file() and not any(e["stock"] for e in out):
        out.append({**_entry(Path(seed), STOCK), "stock": True})
    return out


def _source(model_dir, entry_id, seed=None):
    seed = SEED if seed is None else seed
    if entry_id == ACTIVE:
        return Path(model_dir)
    if entry_id == STOCK:
        return Path(seed)
    if not _ID.fullmatch(entry_id or "") or not (library(model_dir) / entry_id / "model.bin").is_file():
        raise ModelRefused("Такої моделі немає. Оновіть сторінку")
    return library(model_dir) / entry_id


def path_of(model_dir, entry_id, seed=None) -> Path:
    folder = _source(model_dir, entry_id, seed)
    if not (folder / "model.bin").is_file():
        raise ModelRefused("Такої моделі немає. Оновіть сторінку")
    return folder


def add_archive(model_dir, archive) -> dict:
    """Розпакувати архів у бібліотеку: лише відомі файли моделі, без шляхів архіву; перевірка до появи в списку."""
    model_dir, archive = Path(model_dir), Path(archive)
    lib = library(model_dir)
    lib.mkdir(parents=True, exist_ok=True)
    staging = lib / ".upload"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(mode=0o700)
    try:
        for name, size, read in _members(archive):
            if size > MAX_FILE_BYTES:
                raise ModelRefused(f"{name} завеликий")
            if (staging / name).exists():
                raise ModelRefused(f"В архіві два файли {name}: стисніть одну теку моделі")
            with read() as src, open(staging / name, "wb") as out:
                shutil.copyfileobj(src, out)
        version = check(staging)
        with _lock:
            folder = _free_id(model_dir, version)
            staging.rename(folder)
        return _entry(folder, folder.name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _members(archive):
    """(ім'я, розмір, відкрити) для файлів моделі; службове macOS (__MACOSX, ._*) і чуже пропускається."""
    def wanted(path):
        parts = PurePosixPath(path).parts
        return parts and parts[-1] in FILES and "__MACOSX" not in parts
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if not info.is_dir() and wanted(info.filename):
                    yield PurePosixPath(info.filename).name, info.file_size, lambda info=info: z.open(info)
        return
    try:
        with tarfile.open(archive) as t:
            for info in t:
                if info.isfile() and wanted(info.name):
                    yield PurePosixPath(info.name).name, info.size, lambda info=info: t.extractfile(info)
    except tarfile.TarError:
        raise ModelRefused("Це не архів .zip чи .tar.gz") from None


def activate(model_dir, entry_id, *, stop_units, start_units, seed=None) -> dict:
    """Чинна йде в бібліотеку (стандартна — просто прибирається, вона є в образі), обрана стає чинною."""
    seed = SEED if seed is None else seed
    model_dir = Path(model_dir)
    if entry_id == ACTIVE:
        return {"version": _version(model_dir)}
    with _lock:
        source = path_of(model_dir, entry_id, seed)
        version = check(source)
        stopped = stop_units(["asr"])
        try:
            if (model_dir / "model.bin").is_file():
                if _version(model_dir) == STOCK and (Path(seed) / "model.bin").is_file():
                    shutil.rmtree(model_dir)
                else:
                    library(model_dir).mkdir(parents=True, exist_ok=True)
                    model_dir.rename(_free_id(model_dir, _version(model_dir)))
            else:
                shutil.rmtree(model_dir, ignore_errors=True)
            model_dir.parent.mkdir(parents=True, exist_ok=True)
            if entry_id == STOCK:
                shutil.copytree(source, model_dir)
            else:
                source.rename(model_dir)
        finally:
            start_units(stopped or ["asr"])
    return {"version": version}


def remove(model_dir, entry_id):
    if entry_id in (ACTIVE, STOCK):
        raise ModelRefused("Чинну й стандартну модель не видаляють")
    with _lock:
        shutil.rmtree(path_of(model_dir, entry_id))


def zip_to(model_dir, entry_id, out, seed=None):
    """Архів моделі для перенесення на інший пристрій: тека whisper-tiny/ всередині, без стиснення (model.bin не стискається)."""
    folder = path_of(model_dir, entry_id, seed)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name in FILES:
            if (folder / name).is_file():
                z.write(folder / name, f"whisper-tiny/{name}")
    return _version(folder)
