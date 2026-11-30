"""Публічна HTTPS-точка одноразового підключення Android."""

import sqlite3

import requests
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from shared import android_enrollment as enrollment

API = "https://api.tailscale.com/api/v2"
CONNECT_PATH = "/android/connect"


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
    configuration = enrollment.configuration()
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

    @app.get(CONNECT_PATH, response_class=HTMLResponse)
    def connect():
        return HTMLResponse("""<!doctype html><html lang="uk"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Підключення Android · Radio 345</title>
<h1>Підключення Android</h1>
<p>Встановіть APK Radio 345 і відкрийте застосунок.</p>
<p><a id="open-app" hidden>Відкрити Radio 345</a></p>
<details id="manual" hidden><summary>Підключитися за кодом</summary>
<p>Вставте код в налаштуваннях Radio 345 у розділі «Підключення через Telegram».</p>
<input id="code" aria-label="Код підключення" readonly autocomplete="off">
</details>
<script src="/android/connect.js" defer></script></html>""", headers={
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            "Referrer-Policy": "no-referrer",
        })

    @app.get("/android/connect.js")
    def connect_script():
        return Response("""const token = location.hash.slice(1);
if (/^[A-Za-z0-9_-]{43}$/.test(token)) {
  const open = document.getElementById('open-app');
  open.href = 'intent://' + location.hostname + '/android/connect#Intent;scheme=https;'
    + 'package=ua.radio345;S.radio345_activation=' + token + ';end';
  open.hidden = false;
  const field = document.getElementById('code');
  field.value = token;
  document.getElementById('manual').hidden = false;
  field.addEventListener('focus', () => field.select());
}
""", media_type="text/javascript")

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
