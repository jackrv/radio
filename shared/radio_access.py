"""Локальний протокол дозволів радіоефіру. Не залежить від бази даних."""

import json
import re
import socket
from urllib.parse import urlsplit

from shared.paths import place

TAG = "tag:radio-listener"
ANDROID_CONNECT_PATH = "/android/connect"
ANDROID_DOWNLOAD_PATH = "/android/download"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
HOST = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")
FINGERPRINT = re.compile(r"(?:[A-F0-9]{2}:){31}[A-F0-9]{2}")


def android_values(values):
    """(адреса, відбиток, OAuth id, секрет) з налаштувань панелі або None, якщо Android не налаштовано.

    Порожня адреса — нормальний стан: бот візьме адресу Tailscale Funnel цього пристрою.
    """
    public_url = (values.get("RADIO345_ANDROID_URL") or "").strip().rstrip("/")
    try:
        url = urlsplit(public_url)
    except ValueError:
        return None
    fingerprint = (values.get("RADIO345_ANDROID_CERT_SHA256") or "").strip().upper()
    client_id = (values.get("RADIO345_ANDROID_OAUTH_ID") or "").strip()
    secret = (values.get("RADIO345_ANDROID_OAUTH_SECRET") or "").strip()
    own_url = (url.scheme == "https" and HOST.fullmatch(url.netloc)
               and not any((url.path, url.query, url.fragment)) and public_url == f"https://{url.netloc}")
    if ((not public_url or own_url) and FINGERPRINT.fullmatch(fingerprint)
            and client_id and secret):
        return public_url, fingerprint, client_id, secret
    return None


def socket_path(root):
    return place(root, ".local-radio-access", allow_legacy=False) / "socket"


class RadioAccessClient:
    def __init__(self, path):
        self.path = path

    def snapshot(self):
        overrides, nodes = self._call({"op": "snapshot"})
        return overrides, frozenset(nodes)

    def bind(self, token, node):
        return self._call({"op": "bind", "token": token, "node": node})

    def rights(self):
        return self._call({"op": "rights"})

    def _call(self, request):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(1)
            conn.connect(str(self.path))
            conn.sendall(json.dumps(request).encode() + b"\n")
            with conn.makefile("rb") as response:
                line = response.readline(1024 * 1024)
        try:
            if line.endswith(b"\n"):
                return json.loads(line)["result"]
        except (ValueError, TypeError, KeyError):
            pass
        raise OSError("Недоступна служба дозволів радіоефіру")
