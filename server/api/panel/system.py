"""Система: пауза приймача, сховище, копії бази, діагностика."""
from server.api.panel.jobs import start_task
from fastapi import Depends, HTTPException
from typing import Literal

import config
from server.api.panel.models import AudioDevicesUpdate, HighpassUpdate, HomeMoveStart, PauseUpdate
from server.api.panel.common import backups_overview, read_diagnostics, diagnostics_view
from shared.paths import root_of

def mac_update_error():
    from server.mac_update import UpdateError
    return UpdateError


def register(app, ctx):
    db_path = ctx.db_path
    recordings = ctx.recordings
    actor = ctx.actor
    diagnostics_path = ctx.diagnostics_path
    diagnostic_history = ctx.diagnostic_history
    backup_dir = ctx.backup_dir

    @app.post('/api/telegram-sync/{action}')
    def telegram_sync_action(action: Literal['retry','skip'], admin=Depends(actor)):
        from shared.telegram_sync import resolve_failed_corrections
        try:
            return resolve_failed_corrections(db_path, admin, action)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None

    @app.get("/api/receiver-pause")
    def receiver_pause(admin=Depends(actor)):
        from shared.receiver_control import read_pause_state
        return read_pause_state(db_path)

    @app.put("/api/receiver-pause")
    def receiver_pause_update(payload: PauseUpdate, admin=Depends(actor)):
        """Та сама пауза, що в Mini App: мікрофон закривається на N хвилин, 0 — відновити."""
        from shared.receiver_control import PauseVersionConflict, set_pause_minutes
        try:
            return set_pause_minutes(db_path, payload.minutes, expected_revision=payload.expected_revision)
        except PauseVersionConflict:
            raise HTTPException(409, "Стан приймача змінився. Оновіть сторінку.") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    import sys
    from pathlib import Path
    from server import devices
    root = root_of(db_path)
    on_mac = sys.platform == "darwin"
    device_state = None
    if on_mac:
        device_state = devices.Devices(db_path, root, host=devices.pi_host())
    elif Path("/etc/systemd/system/radio345-panel.service").exists():
        device_state = devices.ThisPi(root)   # лише служби й звук самої Pi

    @app.get("/api/devices")
    def device_list(fresh: bool = False, admin=Depends(actor)):
        """З Mac — Mac і Pi; на Pi — лише вона: з Pi на Mac доступу немає."""
        return device_state.read(fresh) if device_state else {"mac": None, "pi": None, "configured": False, "home": None}

    from server.flow import Flow
    flow = Flow(root, host=device_state.host if on_mac else None)

    @app.get("/api/flow")
    def flow_state(after: int | None = None, admin=Depends(actor)):
        result = flow.read(after)
        data = result.get("data")
        if data and data.get("listeners_now") is not None:
            from shared.user_radio_permissions import enrich_connections
            result = {**result, "data": {**data, "listeners_now": enrich_connections(db_path, data["listeners_now"])}}
        return result

    @app.get("/api/listeners")
    def current_listeners(admin=Depends(actor)):
        from shared.user_radio_permissions import enrich_connections
        snapshot = flow.read()
        data, age = snapshot.get("data") or {}, snapshot.get("age_s")
        known = isinstance(age, (int, float)) and age < 6 and isinstance(data.get("listeners_now"), list)
        return {"available": known, "items": enrich_connections(db_path, data["listeners_now"]) if known else [],
                "devices": enrich_connections(db_path, data.get("phones") or [])}

    mover = None
    if on_mac:
        from server import home_move
        mover = home_move.HomeMove(root, home_move.MacSide(root),
                                   home_move.PiSide(device_state.host, root) if device_state.host else None)

    updater = None
    if on_mac:
        from server import pi_update
        updater = pi_update.PiUpdate(root, device_state.host)

    from shared import pull_backup

    @app.get("/api/pi-backups")
    def pi_backups(admin=Depends(actor)):
        return pull_backup.overview() if on_mac else None

    mac_updater = None
    if on_mac:
        from server import mac_update
        from shared.r345_control import Control
        from shared.paths import place
        mac_updater = mac_update.MacUpdate(root, control=Control(place(root, ".radio345-launcher")))

    @app.get("/api/devices/mac/update")
    def mac_update_state(admin=Depends(actor)):
        return mac_updater.read() if mac_updater else {"phase": "idle", "active": False, "available": None}

    @app.post("/api/devices/mac/update", status_code=202)
    def mac_update_start(admin=Depends(actor)):
        if mac_updater is None:
            raise HTTPException(409, "Оновлення — лише з панелі на Mac")
        try:
            mac_updater.start()
        except mac_update.UpdateError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"started": True}

    pi_code = pi_system = None
    if isinstance(device_state, devices.ThisPi):   # картка «Оновлення» на самій Pi
        from server import pi_updates
        pi_code, pi_system = pi_updates.PiCodeUpdate(root), pi_updates.SystemUpdates()

    def this_pi():
        if pi_code is None:
            raise HTTPException(409, "Оновлення системи — лише в панелі на Pi")

    @app.get("/api/pi/updates")
    def pi_updates_state(admin=Depends(actor)):
        if pi_code is None:
            return None
        return {"code": pi_code.read(), "system": pi_system.read()}

    @app.post("/api/pi/updates/code", status_code=202)
    def pi_code_update(admin=Depends(actor)):
        this_pi()
        try:
            pi_code.start()
        except mac_update_error() as exc:
            raise HTTPException(409, str(exc)) from None
        return {"started": True}

    @app.post("/api/pi/updates/system/{kind}", status_code=202)
    def pi_system_update(kind: Literal["check", "upgrade"], admin=Depends(actor)):
        this_pi()
        try:
            pi_system.start(kind)
        except mac_update_error() as exc:
            raise HTTPException(409, str(exc)) from None
        return {"started": True}

    @app.post("/api/pi/reboot", status_code=202)
    def pi_reboot(admin=Depends(actor)):
        this_pi()
        try:
            pi_system.reboot()
        except mac_update_error() as exc:
            raise HTTPException(409, str(exc)) from None
        return {"started": True}

    @app.get("/api/devices/pi/update")
    def pi_update_state(admin=Depends(actor)):
        return updater.read() if updater else {"phase": "idle", "active": False}

    @app.post("/api/devices/pi/update", status_code=202)
    def pi_update_start(admin=Depends(actor)):
        if updater is None:
            raise HTTPException(409, "Оновлення — лише з панелі на Mac")
        if mover.read().get("active"):
            raise HTTPException(409, "Триває перенесення")
        try:
            updater.start()
        except pi_update.UpdateError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"started": True}

    def need_mover():
        if mover is None:
            raise HTTPException(409, "Перенесення — лише з панелі на Mac")
        return mover

    @app.get("/api/home-move")
    def home_move_state(admin=Depends(actor)):
        return mover.read() if mover else {"phase": "idle"}

    @app.get("/api/home-move/check")
    def home_move_check(target: Literal["mac", "pi"], admin=Depends(actor)):
        return need_mover().check(target)

    @app.post("/api/home-move", status_code=202)
    def home_move_start(payload: HomeMoveStart, admin=Depends(actor)):
        if updater is not None and updater.read()["active"]:
            raise HTTPException(409, "Триває оновлення коду Pi")
        try:
            need_mover().start(payload.target, payload.accept_warnings)
        except home_move.MoveError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"started": True}

    @app.post("/api/home-move/rollback", status_code=202)
    def home_move_rollback(admin=Depends(actor)):
        try:
            need_mover().rollback()
        except home_move.MoveError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"started": True}

    @app.post("/api/devices-mode/{mode}")
    def device_mode(mode: Literal["mac", "pi", "off"], admin=Depends(actor)):
        """Режим роботи: увімкнути потрібні служби, зупинити зайві. Зміна дому — /api/home-move."""
        if mover is None:
            raise HTTPException(409, "Режими — лише з панелі на Mac")
        move = mover.read()
        if move.get("active") or move.get("interrupted"):
            raise HTTPException(409, "Перенесення не завершено")
        from shared.busy import Busy, exclusive
        try:
            with exclusive(root):
                return {"note": device_state.apply_mode(mode)}
        except (Busy, devices.Refused) as exc:
            raise HTTPException(409, str(exc)) from None

    @app.get("/api/devices/{device}/audio")
    def device_audio(device: Literal["mac", "pi"], admin=Depends(actor)):
        if device_state is None:
            raise HTTPException(409, "Керування пристроями — лише з панелі на Mac")
        try:
            return device_state.audio(device)
        except devices.Refused as exc:
            raise HTTPException(409, str(exc)) from None

    @app.put("/api/devices/{device}/audio")
    def device_audio_save(device: Literal["mac", "pi"], payload: AudioDevicesUpdate, admin=Depends(actor)):
        from shared import audio_choice
        if device_state is None:
            raise HTTPException(409, "Керування пристроями — лише з панелі на Mac")
        try:
            return device_state.save_audio(device, payload.values.model_dump(), payload.expected_revision)
        except (devices.Refused, audio_choice.Conflict) as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.put("/api/devices/{device}/highpass")
    def device_highpass_save(device: Literal["mac", "pi"], payload: HighpassUpdate, admin=Depends(actor)):
        if device_state is None:
            raise HTTPException(409, "Керування пристроями — лише з панелі на Mac")
        try:
            return device_state.save_highpass(device, payload.enabled)
        except devices.Refused as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/devices/{device}/{process}/{verb}")
    def device_action(device: Literal["mac", "pi"], process: Literal["node", "asr", "panel", "api", "tunnel", "worker"],
                      verb: Literal["start", "stop", "restart"], admin=Depends(actor)):
        if device_state is None:
            raise HTTPException(409, "Керування пристроями — лише з панелі на Mac")
        try:
            device_state.act(device, process, verb)
        except devices.Refused as exc:
            raise HTTPException(409, str(exc)) from None
        return {"sent": True}

    @app.get("/api/storage")
    def storage(admin=Depends(actor)):
        from server.storage_status import storage_status
        return storage_status(db_path, recordings, diagnostic_history, backup_dir)

    @app.get("/api/backups")
    def backups(admin=Depends(actor)):
        return {"items": backups_overview(backup_dir)}


    @app.post('/api/archive-inventory', status_code=202)
    def archive_inventory(admin=Depends(actor)):
        return start_task(ctx, 'archive_inventory', actor_id=admin)

    @app.post("/api/backups", status_code=202)
    def backup_now(admin=Depends(actor)):
        return start_task(ctx, "backup", actor_id=admin,
                                 options={"backup_dir": str(backup_dir)})

    @app.get("/api/diagnostics")
    def diagnostics(admin=Depends(actor)): return read_diagnostics(diagnostics_path)

    @app.get("/api/diagnostics/history")
    def diagnostic_sessions(admin=Depends(actor)):
        return diagnostic_history.list_sessions(limit=min(config.DIAGNOSTICS_HISTORY_MAX_SESSIONS, 1000))

    @app.get("/api/diagnostics/history/{session_id}")
    def diagnostic_session(session_id: str, admin=Depends(actor)):
        try:
            return diagnostics_view(diagnostic_history.load(session_id))
        except FileNotFoundError:
            raise HTTPException(404, "Сесію не знайдено або строк зберігання минув") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
