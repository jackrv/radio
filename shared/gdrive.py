"""Копії бази на Google Drive: вхід за кодом (OAuth для пристроїв без браузера), теки «Radio 345».

Власник один раз створює в Google Cloud OAuth-клієнт типу «TVs and Limited Input devices» і вписує
його ID та секрет у панелі; далі вхід — код на google.com/device. Доступ лише drive.file: застосунок
бачить тільки створені ним самим файли, решту Диска — ні.

Щоб на нових пристроях була лише кнопка, клієнт можна покласти файлом CLIENT_FILE (так, як його віддає
Google Cloud): образ бере його з Mac. Клієнт із бази має перевагу; у git файла немає.

Клієнт і refresh token лежать в app_settings бази, тож після перенесення бази на нову Pi вивантаження
працює далі без нового входу. Панель секретів не показує.
"""
import json
import time

import requests

from shared.paths import place, root_of
from shared.sqlite_connection import get_db

SCOPE = "https://www.googleapis.com/auth/drive.file"
DEVICE_URL = "https://oauth2.googleapis.com/device/code"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
FILES = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER = "Radio 345"
FOLDER_MIME = "application/vnd.google-apps.folder"
CLIENT_KEY, TOKEN_KEY = "gdrive_client", "gdrive_token"
CLIENT_FILE = "google-client.json"
KEEP = 14                      # стільки копій лишається на Диску; старіші видаляються
CHUNK = 8 * 1024 * 1024        # частина відновлюваного вивантаження (кратна 256 КБ)
TIMEOUT = 30
_pending = {}                  # db_path → стан входу за кодом (лише в процесі панелі)


class DriveError(RuntimeError):
    pass


# ---------- Збереження ----------

def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL)""")


def _load(db_path, key):
    with get_db(db_path) as db:
        _ensure(db)
        row = db.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    try:
        return json.loads(row[0]) if row else {}
    except ValueError:
        return {}


def _store(db_path, key, value):
    with get_db(db_path) as db:
        _ensure(db)
        if value is None:
            db.execute("DELETE FROM app_settings WHERE key = ?", (key,))
        else:
            db.execute("INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                       (key, json.dumps(value), time.time()))


def _client(db_path):
    """Клієнт із бази, інакше — з файла {"id", "secret"} чи {"installed": {"client_id", "client_secret"}}."""
    stored = _load(db_path, CLIENT_KEY)
    if stored.get("id"):
        return stored
    try:
        data = json.loads(place(root_of(db_path), CLIENT_FILE).read_text(encoding="utf-8"))
        data = data.get("installed") or data
        found = {"id": data.get("client_id") or data.get("id"), "secret": data.get("client_secret") or data.get("secret")}
    except (OSError, ValueError, AttributeError):
        return {}
    return found if found["id"] and found["secret"] else {}


def save_client(db_path, client_id, secret):
    client_id, secret = (client_id or "").strip(), (secret or "").strip()
    if not client_id.endswith(".apps.googleusercontent.com") or len(client_id) > 200:
        raise DriveError("ID клієнта Google має закінчуватися на .apps.googleusercontent.com")
    if not 10 <= len(secret) <= 200:
        raise DriveError("Секрет клієнта Google порожній або завеликий")
    _store(db_path, CLIENT_KEY, {"id": client_id, "secret": secret})
    _store(db_path, TOKEN_KEY, None)


def status(db_path):
    client, token = _client(db_path), _load(db_path, TOKEN_KEY)
    pending = _pending.get(str(db_path))
    if pending and pending["expires"] < time.time():
        _pending.pop(str(db_path), None)
        pending = None
    return {"client": bool(client.get("id")), "connected": bool(token.get("refresh_token")),
            "code": pending and {"user_code": pending["user_code"], "url": pending["url"]},
            "last_upload": token.get("last_upload"), "last_error": token.get("last_error")}


# ---------- Вхід за кодом ----------

def _http(http):
    return requests if http is None else http


def _post(http, url, data):
    http = _http(http)
    try:
        response = http.post(url, data=data, timeout=TIMEOUT)
    except requests.RequestException:
        raise DriveError("Google не відповідає: перевірте інтернет") from None
    try:
        body = response.json()
    except ValueError:
        body = {}
    return response.status_code, body


def begin_login(db_path, http=None):
    client = _client(db_path)
    if not client.get("id"):
        raise DriveError("Спершу впишіть ID і секрет клієнта Google")
    if _load(db_path, CLIENT_KEY) != client:      # токен дійсний лише зі своїм клієнтом: хай переїжджають разом
        _store(db_path, CLIENT_KEY, client)
    code, body = _post(http, DEVICE_URL, {"client_id": client["id"], "scope": SCOPE})
    if code != 200 or "device_code" not in body:
        raise DriveError("Google не видав код: перевірте, що тип клієнта — «TVs and Limited Input devices»")
    _pending[str(db_path)] = {"device_code": body["device_code"], "user_code": body["user_code"],
                              "url": body.get("verification_url") or body.get("verification_uri"),
                              "interval": max(int(body.get("interval", 5)), 1), "next": 0,
                              "expires": time.time() + int(body.get("expires_in", 1800))}
    return status(db_path)


def poll_login(db_path, http=None, clock=time.time):
    """Один запит до Google не частіше за interval; повертає status()."""
    pending = _pending.get(str(db_path))
    if not pending or clock() < pending["next"]:
        return status(db_path)
    client = _load(db_path, CLIENT_KEY)
    code, body = _post(http, TOKEN_URL, {"client_id": client.get("id"), "client_secret": client.get("secret"),
                                         "device_code": pending["device_code"],
                                         "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
    error = body.get("error")
    if code == 200 and body.get("refresh_token"):
        _pending.pop(str(db_path), None)
        _store(db_path, TOKEN_KEY, {"refresh_token": body["refresh_token"]})
    elif error == "slow_down":
        pending["interval"] += 5
    elif error != "authorization_pending":
        _pending.pop(str(db_path), None)
        raise DriveError("Вхід скасовано або код застарів: почніть ще раз" if error in ("access_denied", "expired_token")
                         else f"Google відмовив у вході ({error or code})")
    pending["next"] = clock() + pending["interval"]
    return status(db_path)


def disconnect(db_path, http=None):
    token = _load(db_path, TOKEN_KEY).get("refresh_token")
    _store(db_path, TOKEN_KEY, None)
    _pending.pop(str(db_path), None)
    if token:
        try:
            _http(http).post(REVOKE_URL, data={"token": token}, timeout=TIMEOUT)
        except requests.RequestException:
            pass   # локально вже забуто; на боці Google доступ можна зняти в обліковому записі


# ---------- Диск ----------

class Drive:
    def __init__(self, db_path, http=None):
        self.db_path, self.http = db_path, _http(http)
        client, self.token = _load(db_path, CLIENT_KEY), _load(db_path, TOKEN_KEY)
        if not self.token.get("refresh_token"):
            raise DriveError("Google Drive не підключено")
        code, body = _post(http, TOKEN_URL, {"client_id": client.get("id"), "client_secret": client.get("secret"),
                                             "refresh_token": self.token["refresh_token"], "grant_type": "refresh_token"})
        if code != 200 or "access_token" not in body:
            raise DriveError("Google Drive відкликав доступ: увійдіть ще раз")
        self.headers = {"Authorization": f"Bearer {body['access_token']}"}

    def _call(self, method, url, expect=(200,), **kwargs):
        try:
            response = getattr(self.http, method)(url, headers={**self.headers, **kwargs.pop("headers", {})},
                                                  timeout=kwargs.pop("timeout", TIMEOUT), **kwargs)
        except requests.RequestException:
            raise DriveError("Google Drive не відповідає: перевірте інтернет") from None
        if response.status_code not in expect:
            raise DriveError(f"Google Drive: помилка HTTP {response.status_code}")
        return response

    def folder(self):
        found = self.token.get("folder_id")
        if found:
            response = self._call("get", f"{FILES}/{found}", expect=(200, 404), params={"fields": "id,trashed"})
            if response.status_code == 200 and not response.json().get("trashed"):
                return found
        listed = self._call("get", FILES, params={
            "q": f"name = '{FOLDER}' and mimeType = '{FOLDER_MIME}' and trashed = false", "fields": "files(id)"}).json()
        found = (listed.get("files") or [{}])[0].get("id") or self._call(
            "post", FILES, json={"name": FOLDER, "mimeType": FOLDER_MIME}, params={"fields": "id"}).json()["id"]
        self.token["folder_id"] = found
        _store(self.db_path, TOKEN_KEY, self.token)
        return found

    def backups(self):
        body = self._call("get", FILES, params={
            "q": f"'{self.folder()}' in parents and trashed = false", "orderBy": "createdTime desc",
            "fields": "files(id,name,size,createdTime)", "pageSize": 100}).json()
        return [{"id": f["id"], "name": f["name"], "size": int(f.get("size") or 0), "created": f.get("createdTime")}
                for f in body.get("files") or [] if f.get("name", "").endswith(".db")]

    def upload(self, path, keep=KEEP):
        size = path.stat().st_size
        start = self._call("post", UPLOAD, params={"uploadType": "resumable"},
                           json={"name": path.name, "parents": [self.folder()]},
                           headers={"X-Upload-Content-Type": "application/octet-stream", "X-Upload-Content-Length": str(size)})
        session, sent = start.headers["Location"], 0
        with open(path, "rb") as source:
            while True:
                chunk = source.read(CHUNK)
                end = sent + len(chunk) - 1
                rng = f"bytes {sent}-{end}/{size}" if chunk else f"bytes */{size}"
                response = self._call("put", session, expect=(200, 201, 308), data=chunk, timeout=120,
                                      headers={"Content-Range": rng})
                sent += len(chunk)
                if response.status_code in (200, 201):
                    break
                if not chunk:
                    raise DriveError("Google Drive не прийняв файл повністю")
        for old in self.backups()[keep:]:
            self._call("delete", f"{FILES}/{old['id']}", expect=(204, 404))
        self.token.update(last_upload={"name": path.name, "at": int(time.time())}, last_error=None)
        _store(self.db_path, TOKEN_KEY, self.token)
        return path.name

    def download(self, file_id, target, limit):
        if not all(c.isalnum() or c in "-_" for c in file_id):
            raise DriveError("Некоректний ідентифікатор файла")
        response = self._call("get", f"{FILES}/{file_id}", params={"alt": "media"}, stream=True, timeout=120)
        written = 0
        with open(target, "wb") as out:
            for chunk in response.iter_content(1024 * 1024):
                written += len(chunk)
                if written > limit:
                    raise DriveError("Файл на Диску завеликий")
                out.write(chunk)
        return written


def upload_quietly(db_path, path, log=None, http=None):
    """Після щоденної копії: на Диск, якщо підключено; помилка лише записується, копія лишається локально."""
    if not _load(db_path, TOKEN_KEY).get("refresh_token"):
        return None
    try:
        return Drive(db_path, http).upload(path)
    except (DriveError, OSError, KeyError) as exc:
        token = _load(db_path, TOKEN_KEY)
        if token:
            token["last_error"] = {"text": str(exc), "at": int(time.time())}
            _store(db_path, TOKEN_KEY, token)
        if log:
            log.warning("Копію не вивантажено на Google Drive: %s", exc)
        return None
