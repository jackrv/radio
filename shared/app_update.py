"""Оновлення Android-застосунку з Pi: версія APK для перевірки в застосунку.

APK лежить у ``.local-data/radio345.apk``, поруч ``radio345.apk.json`` з
``versionCode`` і ``versionName`` (його пише tools/publish_android.sh).
SHA-256 рахуємо самі й тримаємо, доки файл не змінився.
"""

import hashlib
import json
import threading

_lock = threading.Lock()
_cache = {}


def meta_path(apk):
    return apk.with_name(apk.name + ".json")


def _sha256(apk, stat):
    key = (str(apk), stat.st_mtime_ns, stat.st_size)
    with _lock:
        if key in _cache:
            return _cache[key]
    digest = hashlib.sha256()
    with apk.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    value = digest.hexdigest()
    with _lock:
        _cache.clear()
        _cache[key] = value
    return value


def release(apk):
    """Опис APK для застосунку або None, якщо файлу чи опису немає."""
    try:
        stat = apk.stat()
        meta = json.loads(meta_path(apk).read_text(encoding="utf-8"))
        code, name = meta["versionCode"], meta["versionName"]
        if not isinstance(code, int) or isinstance(code, bool) or code <= 0 or not isinstance(name, str):
            return None
        return {"versionCode": code, "versionName": name[:32], "size": stat.st_size,
                "sha256": _sha256(apk, stat)}
    except (OSError, ValueError, KeyError, TypeError):
        return None
