"""Режим налаштування свіжої Pi: сторінка майстра в домашній мережі, доки немає Tailscale.

Панель слухає лише адресу Tailscale і вимагає ключ, тож на свіжій Pi вона недоступна. Ця служба
(radio345-setup) працює, лише поки Tailscale не підключено і в базі немає адміністратора:
налаштована Pi з розлогіненим Tailscale не відкривається в домашню мережу. Сторінка та сама,
що вкладка «Майстер», але з домашньої мережі доступна лише одна дія — підключити Tailscale.
Після підключення той, хто натиснув «Підключити», отримує посилання на панель із ключем,
а служба завершується, звільняючи порт для панелі.

  python -m server.setup_mode            сервер (порт панелі 8766, усі адреси)
  python -m server.setup_mode --needed   код 0, якщо режим потрібен (ExecCondition служби)
  python -m server.setup_mode --force --port 8767   спробувати на налаштованій Pi
"""

import argparse
import json
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import config

ROOT = Path(__file__).resolve().parent.parent
PANEL_DIR = ROOT / "local_admin"
TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
PORT = 8766
LINGER_S = 120          # після підключення: час забрати посилання на панель
COOKIE = "radio345_setup"


def tailscale_status(run=subprocess.run) -> dict:
    cli = shutil.which("tailscale")
    if not cli:
        return {}
    try:
        out = run([cli, "status", "--json"], capture_output=True, text=True, timeout=5).stdout
        return json.loads(out or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def has_admin(db_path=None) -> bool:
    from shared.user_store import has_active_admin
    return has_active_admin(db_path or config.DB_PATH)


def bot_token(db_path=None) -> str:
    """Токен бота з бази (майстер)."""
    from shared.bot_settings import bot_token as stored
    return stored(db_path or config.DB_PATH)


def needed(status=None, admin=None) -> bool:
    status = tailscale_status() if status is None else status
    admin = has_admin() if admin is None else admin
    return status.get("BackendState") != "Running" and not admin


class SetupMode:
    def __init__(self, status_fn=tailscale_status, start_login=None, capability=None, clock=time.monotonic):
        self.status_fn, self.clock = status_fn, clock
        self.start_login = start_login or self._start_login
        self.capability = capability
        self.owner: str | None = None        # cookie того, хто натиснув «Підключити»
        self.running_since: float | None = None
        self.handed_over = False             # посилання на панель відкрито: порт можна звільняти одразу
        self.process = None
        self.error: str | None = None        # чому «tailscale up» завершився без входу

    def _start_login(self):
        cli = shutil.which("tailscale")
        if not cli:
            raise RuntimeError("Tailscale не встановлено")
        # Неблокувальний вхід: посилання з'являється в `tailscale status --json` (AuthURL).
        self.process = subprocess.Popen([cli, "up", "--ssh"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                        start_new_session=True)

    def login(self) -> str:
        if self.owner is None:
            self.owner = secrets.token_urlsafe(24)
        if self.status_fn().get("BackendState") != "Running" and (self.process is None or self.process.poll() is not None):
            self.error = None
            self.start_login()
        return self.owner

    def login_error(self) -> str | None:
        """Вхід завершився помилкою: останній рядок tailscale. Без цього сторінка чекала б посилання вічно."""
        if self.error is None and self.process is not None and self.process.poll():
            lines = [x.strip() for x in (self.process.stderr.read() if self.process.stderr else "").splitlines() if x.strip()]
            self.error = (lines[-1] if lines else f"tailscale завершився з кодом {self.process.returncode}")[:200]
        return self.error

    @staticmethod
    def owner_device(status: dict, ip: str | None, host: str | None) -> bool:
        """Запит через Tailscale з іншого пристрою того самого облікового запису, на справжнє ім'я цієї Pi.

        Такий пристрій однаково пустить і панель; перевірка Host — від чужих сайтів (DNS rebinding).
        """
        from shared.radio_stream import _peer_table
        me = status.get("Self") or {}
        name = (me.get("DNSName") or "").rstrip(".").lower()
        own = set(me.get("TailscaleIPs") or ())
        return bool(ip and ip not in own and name and (host or "").lower() in {name, name.split(".")[0], *own}
                    and _peer_table(status).get(ip, {}).get("owner"))

    def tailscale(self, cookie: str | None, ip: str | None = None, host: str | None = None) -> dict:
        status = self.status_fn()
        state = status.get("BackendState", "")
        result = {"state": state, "auth_url": status.get("AuthURL") or None, "started": self.owner is not None}
        if state != "Running" and (error := self.login_error()):
            result.update(started=False, error=error)
        if state == "Running":
            if self.running_since is None:
                self.running_since = self.clock()
            name = ((status.get("Self") or {}).get("DNSName") or "").rstrip(".")
            result["name"] = name
            clicked = bool(cookie and self.owner and secrets.compare_digest(cookie, self.owner))
            if name and (clicked or self.owner_device(status, ip, host)):
                key = self.capability() if callable(self.capability) else self.capability
                result["panel_url"] = f"http://{name}:{PORT}/?view=wizard#{key}"
        return result

    def hand_over(self, ip: str | None, host: str | None) -> bool:
        """Власник уже відкрив посилання на панель: чекати решту LINGER_S нема чого."""
        status = self.status_fn()
        if status.get("BackendState") != "Running" or not self.owner_device(status, ip, host):
            return False
        self.handed_over = True
        return True

    def finished(self) -> bool:
        return self.handed_over or self.running_since is not None and self.clock() - self.running_since > LINGER_S


def shell_html() -> str:
    css = "".join(f'<link rel="stylesheet" href="/css/{n}.css">' for n in ("base", "shell", "services", "data", "settings"))
    return ('<!doctype html><html lang="uk"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            '<meta name="theme-color" content="#0b111a"><title>Radio 345 · налаштування</title>'
            f'{css}</head><body>'
            '<main class="setup-shell" id="app"><p class="muted">Завантаження…</p></main>'
            '<script type="module">import { html, render } from "/js/lib.js"; import Setup from "/js/pages/setup.js";'
            'const app = document.getElementById("app"); app.textContent = ""; render(html`<${Setup} mode="setup" />`, app);</script></body></html>')


def create_app(mode: SetupMode, db_path=None, root=ROOT):
    from fastapi import FastAPI, HTTPException, Request, Response
    from fastapi.responses import HTMLResponse, JSONResponse
    from server.setup_status import collect

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/")
    def home():
        return HTMLResponse(shell_html(), headers={"Cache-Control": "no-store"})

    @app.get("/api/setup")
    def status():
        # Лише стан, без токенів (у режимі налаштування сторінку бачить уся домашня мережа).
        # Токен лише для «є бот чи ні» (крок повертає тільки true/false), назовні не йде.
        result = collect(root, db_path or config.DB_PATH, bot_token(db_path))
        result["mode"] = "setup"
        return result

    @app.get("/api/setup/tailscale")
    def tailscale(request: Request):
        return mode.tailscale(request.cookies.get(COOKIE), request.client and request.client.host, request.url.hostname)

    @app.post("/api/setup/tailscale")
    def tailscale_login(request: Request):
        try:
            owner = mode.login()
        except (OSError, RuntimeError) as exc:
            raise HTTPException(503, f"Не вдалося запустити вхід Tailscale: {exc}") from None
        response = JSONResponse(mode.tailscale(owner))
        response.set_cookie(COOKIE, owner, httponly=True, samesite="strict")
        return response

    @app.post("/api/setup/tailscale/done")
    def hand_over(request: Request):
        if not mode.hand_over(request.client and request.client.host, request.url.hostname):
            raise HTTPException(403, "Лише з пристрою власника через Tailscale")
        return {"ok": True}

    @app.get("/{folder}/{name:path}")
    def static(folder: str, name: str):
        base = (PANEL_DIR / folder).resolve()
        path = (base / name).resolve()
        if folder not in ("js", "css", "vendor") or not path.is_relative_to(base) \
                or path.suffix not in TYPES or not path.is_file():
            raise HTTPException(404)
        return Response(path.read_text(), media_type=TYPES[path.suffix])

    return app


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Режим налаштування Radio 345 (до Tailscale)")
    parser.add_argument("--needed", action="store_true", help="лише перевірити, чи потрібен режим (код 0 — так)")
    parser.add_argument("--force", action="store_true", help="запустити навіть на налаштованій Pi (для перевірки)")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    if args.needed:
        return 0 if needed() else 1
    if not args.force and not needed():
        print("Режим налаштування не потрібен: Tailscale підключено або адміністратор уже є")
        return 0

    import uvicorn
    from server.api.local_dashboard import load_capability
    mode = SetupMode(capability=load_capability)
    server = uvicorn.Server(uvicorn.Config(create_app(mode), host="0.0.0.0", port=args.port, log_level="warning",
                                           proxy_headers=False))

    def watch():
        tick = 0
        while not server.should_exit:
            time.sleep(1)
            tick += 1
            if not args.force:
                if tick % 5 == 0:
                    mode.tailscale(None)      # фіксує момент підключення навіть без відкритої сторінки
                if mode.finished():
                    print("Tailscale підключено: режим налаштування завершено, далі — панель")
                    server.should_exit = True
    threading.Thread(target=watch, daemon=True).start()
    print(f"Режим налаштування: http://{__import__('socket').gethostname()}.local:{args.port}/", flush=True)
    try:
        server.run()
    except KeyboardInterrupt:
        print("Зупинено")
    return 0


if __name__ == "__main__":
    sys.exit(main())
