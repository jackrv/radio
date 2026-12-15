"""Google Drive для копій бази: клієнт OAuth, вхід за кодом, вивантаження, список (у т. ч. для майстра)."""
import threading

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field


class ClientPayload(BaseModel):
    id: str = Field(default="", max_length=200)
    secret: str = Field(default="", max_length=200)


_uploading = threading.Lock()


def register(app, ctx):
    from shared import gdrive

    def guarded(call, *args, **kwargs):
        try:
            return call(*args, **kwargs)
        except gdrive.DriveError as exc:
            raise HTTPException(422, str(exc)) from None

    def state():
        return {**guarded(gdrive.poll_login, ctx.db_path), "uploading": _uploading.locked()}

    @app.get("/api/gdrive")
    def drive_status(admin=Depends(ctx.actor)):
        return state()

    @app.put("/api/gdrive/client")
    def drive_client(payload: ClientPayload, admin=Depends(ctx.actor)):
        guarded(gdrive.save_client, ctx.db_path, payload.id, payload.secret)
        return state()

    @app.post("/api/gdrive/login")
    def drive_login(admin=Depends(ctx.actor)):
        guarded(gdrive.begin_login, ctx.db_path)
        return state()

    @app.delete("/api/gdrive")
    def drive_disconnect(admin=Depends(ctx.actor)):
        gdrive.disconnect(ctx.db_path)
        return state()

    @app.get("/api/gdrive/backups")
    def drive_backups(admin=Depends(ctx.actor)):
        return {"items": guarded(lambda: gdrive.Drive(ctx.db_path).backups())}

    @app.post("/api/gdrive/upload", status_code=202)
    def drive_upload(admin=Depends(ctx.actor)):
        """Найновішу локальну копію — на Диск у фоні; результат — у last_upload/last_error стану."""
        from shared.db_backup import auto_backups
        latest = max(auto_backups(ctx.backup_dir), key=lambda p: p.stat().st_mtime, default=None)
        if latest is None:
            raise HTTPException(409, "Локальних копій ще немає: спершу «Створити копію»")
        if not _uploading.acquire(blocking=False):
            raise HTTPException(409, "Вивантаження вже триває")

        def run():
            try:
                gdrive.upload_quietly(ctx.db_path, latest)
            finally:
                _uploading.release()
        threading.Thread(target=run, name="gdrive-upload", daemon=True).start()
        return state()
