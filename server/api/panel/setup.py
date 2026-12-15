"""Майстер першого ввімкнення: стан кроків і дії кроку Telegram."""
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field

from shared.paths import root_of

BOT_UNIT = "radio345-bot"


class MiniappPayload(BaseModel):
    on: bool


class WifiPayload(BaseModel):
    ssid: str = Field(default="", max_length=64)
    password: str = Field(default="", max_length=64)
    hidden: bool = False


class TokenPayload(BaseModel):
    token: str = Field(default="", max_length=100)


def telegram_get_me(token, urlopen=urllib.request.urlopen):
    """{"username", "name"} або HTTPException; текст помилок без токена."""
    try:
        with urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise HTTPException(400, "Telegram не прийняв токен: перевірте, що скопіювали його повністю"
                            if exc.code in (401, 404) else f"Telegram відповів HTTP {exc.code}") from None
    except (OSError, ValueError):
        raise HTTPException(502, "Немає зв'язку з Telegram: перевірте інтернет на Pi") from None
    bot = data.get("result") if isinstance(data, dict) and data.get("ok") else None
    if not isinstance(bot, dict) or not bot.get("username"):
        raise HTTPException(502, "Telegram повернув незрозумілу відповідь")
    return {"username": bot["username"], "name": bot.get("first_name", "")}


def restart_bot(run=subprocess.run):
    """Перезапустити службу з ботом (Pi, polkit дозволяє restart). False — перезапустіть вручну."""
    if not sys.platform.startswith("linux") or not shutil.which("systemctl"):
        return False
    try:
        return run(["systemctl", "--no-block", "restart", BOT_UNIT], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


MAX_IMPORT_BYTES = 2 * 1024 ** 3


def systemd_units(run=subprocess.run):
    """(stop, start) для служб radio345-* на Pi; на інших системах — нічого не робити."""
    linux = sys.platform.startswith("linux") and shutil.which("systemctl")

    def stop(names):
        stopped = []
        for name in names if linux else ():
            unit = f"radio345-{name}"
            if run(["systemctl", "is-active", "--quiet", unit]).returncode == 0:
                run(["systemctl", "stop", unit], capture_output=True, timeout=60)
                stopped.append(name)
        return stopped

    def start(names):
        for name in names if linux else ():
            run(["systemctl", "start", f"radio345-{name}"], capture_output=True, timeout=60)
    return stop, start


def register(app, ctx):
    @app.get("/api/setup")
    def setup_status(admin=Depends(ctx.actor)):
        from server.setup_status import collect
        from shared.bot_settings import bot_token
        return collect(root_of(ctx.db_path), ctx.db_path, bot_token(ctx.db_path))

    @app.post("/api/setup/telegram/check")
    def telegram_check(payload: TokenPayload, admin=Depends(ctx.actor)):
        from shared.bot_settings import bot_token, valid_token
        token = payload.token.strip() or bot_token(ctx.db_path)
        if not valid_token(token):
            raise HTTPException(400, "Це не схоже на токен BotFather: число, двокрапка, довгий ключ")
        return telegram_get_me(token)

    @app.post("/api/setup/telegram/token")
    def telegram_save(payload: TokenPayload, admin=Depends(ctx.actor)):
        from shared.bot_settings import save_token, valid_token
        token = payload.token.strip()
        if not valid_token(token):
            raise HTTPException(400, "Це не схоже на токен BotFather: число, двокрапка, довгий ключ")
        bot = telegram_get_me(token)
        save_token(ctx.db_path, token)
        return {**bot, "restarted": restart_bot()}

    @app.post("/api/setup/telegram/claim")
    def telegram_claim(admin=Depends(ctx.actor)):
        from shared.user_store import has_active_admin
        from shared.bot_settings import bot_token, new_claim
        if has_active_admin(ctx.db_path):
            raise HTTPException(409, "Адміністратор уже є")
        token = bot_token(ctx.db_path)
        if not token:
            raise HTTPException(409, "Спершу збережіть токен бота")
        bot = telegram_get_me(token)
        code = new_claim(ctx.db_path)
        return {**bot, "link": f"https://t.me/{bot['username']}?start={code}"}

    @app.post("/api/setup/miniapp")
    def miniapp_switch(payload: MiniappPayload, admin=Depends(ctx.actor)):
        """Позначка miniapp-on і служби api+tunnel (polkit дозволяє панелі start/stop): root не потрібен."""
        from server.miniapp_tunnel import enabled_flag
        flag = enabled_flag(root_of(ctx.db_path))
        stop, start = systemd_units()
        if payload.on:
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.touch()
            start(["api", "tunnel"])
        else:
            flag.unlink(missing_ok=True)
            stop(["tunnel"])
        return {"on": payload.on}

    # «Мережа»: збережені Wi-Fi; нова мережа лише додається (автопідключення), поточна не перемикається.
    @app.get("/api/setup/wifi")
    def wifi_list(admin=Depends(ctx.actor)):
        from server import wifi_known
        if not wifi_known.available():
            return {"available": False, "saved": [], "visible": []}
        try:
            return {"available": True, "saved": wifi_known.saved(), "visible": wifi_known.visible()}
        except wifi_known.WifiError as exc:
            raise HTTPException(502, str(exc)) from None

    @app.post("/api/setup/wifi")
    def wifi_add(payload: WifiPayload, admin=Depends(ctx.actor)):
        from server import wifi_known
        if not wifi_known.available():
            raise HTTPException(409, "Мережею цього пристрою керує система")
        try:
            wifi_known.add(payload.ssid.strip(), payload.password, payload.hidden)
        except wifi_known.WifiError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"saved": wifi_known.saved()}

    @app.delete("/api/setup/wifi/{name}")
    def wifi_remove(name: str, admin=Depends(ctx.actor)):
        from server import wifi_known
        if not wifi_known.available():
            raise HTTPException(409, "Мережею цього пристрою керує система")
        try:
            wifi_known.remove(name)
        except wifi_known.WifiError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"saved": wifi_known.saved()}

    # Крок «База»: файл events.db (чи копія з «Резервних копій») з браузера або з Google Drive.
    # Лише на свіжій Pi (без адміністратора); поточна база — спершу в копію.
    def import_guard():
        from shared.user_store import has_active_admin
        if has_active_admin(ctx.db_path):
            raise HTTPException(409, "У поточній базі вже є адміністратор: перенесення лише для свіжої Pi")

    def temp_file():
        import os
        import tempfile
        folder = os.fspath(ctx.backup_dir)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix="import-", suffix=".db", dir=folder)
        return fd, temp

    def drop(temp):
        import os
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(temp + suffix)
            except FileNotFoundError:
                pass

    def import_file(temp):
        from shared.user_store import has_active_admin
        from shared.db_backup import create_backup
        from shared.db_import import ImportRefused, import_database
        stop, start = systemd_units()
        try:
            return import_database(temp, ctx.db_path, ctx.backup_dir, has_admin=has_active_admin,
                                   stop_units=stop, start_units=start, backup=create_backup)
        except ImportRefused as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/setup/database/import")
    async def database_import(request: Request, admin=Depends(ctx.actor)):
        import os
        from starlette.concurrency import run_in_threadpool   # зупинка служб і копія — не в циклі подій
        import_guard()
        fd, temp = temp_file()
        try:
            size = 0
            with os.fdopen(fd, "wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_IMPORT_BYTES:
                        raise HTTPException(413, "Файл завеликий (понад 2 ГБ)")
                    out.write(chunk)
            if not size:
                raise HTTPException(400, "Файл порожній")
            return await run_in_threadpool(import_file, temp)
        finally:
            drop(temp)

    @app.post("/api/setup/database/drive/{file_id}")
    def database_from_drive(file_id: str, admin=Depends(ctx.actor)):
        import os
        from shared.gdrive import Drive, DriveError
        import_guard()
        fd, temp = temp_file()
        os.close(fd)
        try:
            try:
                Drive(ctx.db_path).download(file_id, temp, MAX_IMPORT_BYTES)
            except DriveError as exc:
                raise HTTPException(502, str(exc)) from None
            return import_file(temp)
        finally:
            drop(temp)

    # Моделі розпізнавання: чинна, бібліотека, стандартна з образу; нова — одним архівом .zip/.tar.gz.
    def model_dir():
        import config
        return config.TINY_MODEL_DIR

    def refused(call, *args, **kwargs):
        from shared.model_library import ModelRefused
        try:
            return call(*args, **kwargs)
        except ModelRefused as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/api/models")
    def models_list(admin=Depends(ctx.actor)):
        from shared.model_library import models
        return {"models": models(model_dir())}

    @app.post("/api/models")
    async def models_add(request: Request, admin=Depends(ctx.actor)):
        import os
        import tempfile
        from starlette.concurrency import run_in_threadpool
        from shared.model_library import add_archive, library
        folder = library(model_dir())
        folder.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".archive-", dir=folder)
        try:
            size = 0
            with os.fdopen(fd, "wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_IMPORT_BYTES:
                        raise HTTPException(413, "Архів завеликий (понад 2 ГБ)")
                    out.write(chunk)
            if not size:
                raise HTTPException(400, "Файл порожній")
            return await run_in_threadpool(refused, add_archive, model_dir(), temp)
        finally:
            os.unlink(temp)

    @app.post("/api/models/{entry_id}/activate")
    def models_activate(entry_id: str, admin=Depends(ctx.actor)):
        from shared.model_library import activate
        stop, start = systemd_units()
        return refused(activate, model_dir(), entry_id, stop_units=stop, start_units=start)

    @app.delete("/api/models/{entry_id}", status_code=204)
    def models_remove(entry_id: str, admin=Depends(ctx.actor)):
        from shared.model_library import remove
        refused(remove, model_dir(), entry_id)

    @app.get("/api/models/{entry_id}/download")
    def models_download(entry_id: str, admin=Depends(ctx.actor)):
        import os
        import tempfile
        from fastapi.responses import FileResponse
        from starlette.background import BackgroundTask
        from shared.model_library import library, zip_to
        folder = library(model_dir())
        folder.mkdir(parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".download-", suffix=".zip", dir=folder)
        os.close(fd)
        try:
            version = refused(zip_to, model_dir(), entry_id, temp)
        except BaseException:
            os.unlink(temp)
            raise
        name = f"whisper-tiny-{version or 'model'}.zip"
        return FileResponse(temp, media_type="application/zip", filename=name, background=BackgroundTask(os.unlink, temp))
