"""Люди: користувачі й активність."""
from fastapi import Depends, HTTPException

from shared.management.common import ManagementConflict
from server.management.users import (
    archive_tailscale_profile, archive_user, list_tailscale_users, list_users,
    write_tailscale_link, write_tailscale_listener, write_user,
)
from server.api.panel.models import TailscaleArchive, TailscaleListenerUpdate, TailscaleUserLink, UserArchive, UserUpdate

def register(app, ctx):
    db_path = ctx.db_path
    actor = ctx.actor

    @app.get("/api/users")
    def users_list(archived: bool = False, admin=Depends(actor)):
        """Користувачі з версіями для правки (ролі, доступ, назва, режим сповіщень)."""
        return list_users(db_path, admin, archived=archived)

    @app.get("/api/users/tailscale")
    def tailscale_users(admin=Depends(actor)):
        try:
            return list_tailscale_users(db_path, admin)
        except PermissionError:
            raise HTTPException(403, "Недостатньо прав") from None

    @app.put("/api/users/tailscale/{tailscale_id}")
    def tailscale_link(tailscale_id: str, payload: TailscaleUserLink, admin=Depends(actor)):
        user_id = int(payload.user_id) if payload.user_id is not None else None
        try:
            return write_tailscale_link(db_path, admin, tailscale_id, user_id, payload.expected_version)
        except ManagementConflict as exc:
            raise HTTPException(409, str(exc)) from None
        except PermissionError:
            raise HTTPException(403, "Недостатньо прав") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.put("/api/users/tailscale/{tailscale_id}/listen")
    def tailscale_listener(tailscale_id: str, payload: TailscaleListenerUpdate, admin=Depends(actor)):
        try:
            return write_tailscale_listener(db_path, admin, tailscale_id, payload.enabled, payload.expected_version)
        except ManagementConflict as exc:
            raise HTTPException(409, str(exc)) from None
        except PermissionError:
            raise HTTPException(403, "Недостатньо прав") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.put("/api/users/tailscale/{tailscale_id}/archive")
    def tailscale_archive(tailscale_id: str, payload: TailscaleArchive, admin=Depends(actor)):
        try:
            return archive_tailscale_profile(db_path, admin, tailscale_id, payload.archived, payload.expected_version)
        except ManagementConflict as exc:
            raise HTTPException(409, str(exc)) from None
        except PermissionError:
            raise HTTPException(403, "Недостатньо прав") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.put("/api/users/{user_id}")
    def user_update(user_id: int, payload: UserUpdate, admin=Depends(actor)):
        """Ті самі перевірки, що були в Mini App: версія, останній адміністратор, дозволені режими."""
        try:
            return write_user(db_path, admin, user_id, payload.role, payload.enabled,
                              payload.expected_version, payload.display_name, payload.notify_mode,
                              android_listen=payload.android_listen,
                              **({"radio_transmit": payload.radio_transmit} if "radio_transmit" in payload.model_fields_set else {}))
        except ManagementConflict as exc:
            raise HTTPException(409, str(exc)) from None
        except PermissionError:
            raise HTTPException(403, "Недостатньо прав") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.put("/api/users/{user_id}/archive")
    def user_archive(user_id: int, payload: UserArchive, admin=Depends(actor)):
        try:
            return archive_user(db_path, admin, user_id, payload.archived, payload.expected_version)
        except ManagementConflict as exc:
            raise HTTPException(409, str(exc)) from None
        except PermissionError:
            raise HTTPException(403, "Недостатньо прав") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/api/activity")
    def activity(user_id: int | None = None, admin=Depends(actor)):
        """Дії користувача з Mini App і бота (журнал з 16.11.2026) та його статистика."""
        from server import user_activity
        people = user_activity.users(db_path)
        if user_id is None and people:
            user_id = people[0]["user_id"]
        if user_id is not None and all(p["user_id"] != user_id for p in people):
            raise HTTPException(404, "Користувача не знайдено")
        return {"users": people, "selected": user_activity.overview(db_path, user_id) if user_id is not None else None}
