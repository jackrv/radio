"""Публічна HTTPS-точка одноразового підключення Android."""

import sqlite3
from html import escape
from pathlib import Path

import requests
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse

from shared import android_enrollment as enrollment
from shared.paths import place, root_of
from shared.radio_access import ANDROID_CONNECT_PATH, ANDROID_DOWNLOAD_PATH

API = "https://api.tailscale.com/api/v2"
ASSETS = Path(__file__).parent


def mint_key(client_id, secret):
    token_response = requests.post(
        f"{API}/oauth/token",
        data={"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret,
              "scope": "auth_keys", "tags": enrollment.TAG}, timeout=8, allow_redirects=False,
    )
    token_response.raise_for_status()
    access_token = token_response.json()["access_token"]
    key_response = requests.post(
        f"{API}/tailnet/-/keys", headers={"Authorization": f"Bearer {access_token}"},
        json={"capabilities": {"devices": {"create": {
            "reusable": False, "ephemeral": False, "preauthorized": True, "tags": [enrollment.TAG],
        }}}, "expirySeconds": 86400, "description": "Radio 345 Android listener"},
        timeout=8, allow_redirects=False,
    )
    key_response.raise_for_status()
    key = key_response.json()["key"]
    if not isinstance(key, str) or not key.startswith("tskey-auth-"):
        raise ValueError("Некоректний ключ пристрою")
    return key


def register(app, db_path):
    configuration = enrollment.configuration(db_path)
    if configuration is None:
        return
    _, fingerprint, client_id, secret = configuration

    @app.get("/.well-known/assetlinks.json")
    def asset_links():
        return [{
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {"namespace": "android_app", "package_name": "ua.radio345",
                       "sha256_cert_fingerprints": [fingerprint]},
        }]

    template = (ASSETS / "android_connect.html").read_text(encoding="utf-8")

    def connect_page(notice="", status_code=200):
        script = '<script src="/android/connect.js" defer></script>' if status_code == 200 else ""
        return HTMLResponse(template.replace("<!--notice-->", escape(notice)).replace("<!--script-->", script),
                            status_code=status_code, headers={
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                                       "frame-ancestors 'none'; base-uri 'none'",
            "Referrer-Policy": "no-referrer",
        })

    @app.get(ANDROID_CONNECT_PATH, response_class=HTMLResponse)
    @app.get(ANDROID_DOWNLOAD_PATH, response_class=HTMLResponse)
    def connect():
        return connect_page()

    @app.get("/android/connect.css")
    def connect_style():
        return FileResponse(ASSETS / "android_connect.css", media_type="text/css")

    @app.get("/android/connect.js")
    def connect_script():
        return FileResponse(ASSETS / "android_connect.js", media_type="text/javascript")

    @app.get("/android/apk")
    def download_apk(code: str = ""):
        try:
            if not enrollment.can_download(db_path, code):
                return connect_page("Посилання прострочено або вже використано. Надішліть /start у Telegram.", 410)
            apk = place(root_of(db_path), ".local-android-apk", allow_legacy=False)
            if apk.is_file():
                return FileResponse(apk, media_type="application/vnd.android.package-archive",
                                    filename="Radio345.apk")
        except (OSError, sqlite3.Error):
            pass
        return connect_page("APK тимчасово недоступний. Спробуйте пізніше.", 503)

    @app.post("/android/claim")
    def claim_key(request: Request):
        prefix, _, token = request.headers.get("authorization", "").partition(" ")
        if prefix != "Bearer" or not enrollment.TOKEN.fullmatch(token):
            raise HTTPException(401, "Недійсний код підключення")
        try:
            if not enrollment.claim(db_path, token):
                raise HTTPException(410, "Код підключення прострочено або вже використано")
            try:
                return {"auth_key": mint_key(client_id, secret)}
            except (requests.RequestException, KeyError, ValueError, TypeError):
                enrollment.release_failed_claim(db_path, token)
                raise HTTPException(503, "Підключення тимчасово недоступне") from None
        except sqlite3.Error:
            raise HTTPException(503, "База користувачів недоступна") from None
