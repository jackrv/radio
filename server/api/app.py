"""Защищённый HTTP API Radio 345."""

import sqlite3
from typing import Literal

from pydantic import BaseModel, Field

from fastapi import Depends, FastAPI, HTTPException, Request, Query
from fastapi.middleware.cors import CORSMiddleware

from server.miniapp_auth import (
    TelegramAuthError,
    verify_init_data,
)
from shared.user_store import PERMISSIONS, require_permission
from shared.miniapp_correction_editor import (
    CorrectionConflict,
    decide_learning,
    load_edit_draft,
    save_edit_draft,
)
from server.receiver_status import read_receiver_status
from shared.receiver_control import (
    read_pause_state,
    set_pause_minutes,
    PauseVersionConflict,
)
from shared.user_notify_store import (
    allowed_modes,
    load_user_mode,
    save_user_mode,
)
from server.api.management import management_router
from server.user_activity import record as record_activity, touch_open
from server.user_profiles import remember_verified_profile



class NotificationModeUpdate(BaseModel):
    mode: Literal["all", "watch", "commands", "off"]



class ReceiverControlUpdate(BaseModel):
    minutes: int = Field(ge=0, le=60, strict=True)
    expected_revision: int | None = Field(
        default=None, ge=0, strict=True
    )


class CorrectionDraftUpdate(BaseModel):
    fix_id: str = Field(pattern=r"^(?:db:[1-9][0-9]{0,17}|mem:[0-9a-f]{32})$")
    expected_text: str = Field(max_length=5000)
    corrected_text: str = Field(min_length=1, max_length=5000)


class TextCheck(BaseModel):
    text: str = Field(max_length=5000)
    # Подія чи фраза, яку виправляють: за її датою беруться коди доби.
    fix_id: str | None = Field(default=None, pattern=r"^(?:db:[1-9][0-9]{0,17}|mem:[0-9a-f]{32})$")


class LearningDecision(BaseModel):
    fix_id: str = Field(pattern=r"^(?:db:[1-9][0-9]{0,17}|mem:[0-9a-f]{32})$")
    expected_text: str = Field(max_length=5000)
    original: str = Field(min_length=1, max_length=200)
    corrected: str = Field(min_length=1, max_length=200)
    decision: str = Field(pattern=r"^(?:confirmed|rejected|pending)$")


def create_app(db_path, bot_token):
    if not bot_token or not bot_token.strip():
        raise ValueError("Не задан TELEGRAM_BOT_TOKEN")

    app = FastAPI(
        title="Radio 345 API",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    from server.api.android_enrollment import register as register_android_enrollment
    register_android_enrollment(app, db_path)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["https://jackrv.github.io"],
        allow_credentials=False,
        allow_methods=["GET", "PUT"],
        allow_headers=["Authorization", "ngrok-skip-browser-warning"],
        max_age=300,
    )

    @app.middleware("http")
    async def prevent_private_data_caching(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def current_user(request: Request):
        auth = request.headers.get("authorization", "")
        prefix, separator, init_data = auth.partition(" ")

        if (
            prefix.lower() != "tma"
            or not separator
            or not init_data
            or init_data != init_data.strip()
        ):
            raise HTTPException(
                status_code=401,
                detail="Потрібна авторизація Telegram",
            )

        try:
            verified_user = verify_init_data(
                init_data,
                bot_token,
                max_age=3600,
                return_user=True,
            )
            user_id = verified_user["id"]
        except TelegramAuthError:
            raise HTTPException(
                status_code=401,
                detail="Недійсна авторизація Telegram",
            ) from None

        try:
            role = require_permission(
                db_path,
                user_id,
                "status.read",
            )
            remember_verified_profile(db_path, verified_user)
            touch_open(db_path, user_id)
        except PermissionError:
            raise HTTPException(
                status_code=403,
                detail="Доступ заборонено",
            ) from None
        except sqlite3.Error:
            raise HTTPException(
                status_code=503,
                detail="База користувачів недоступна",
            ) from None

        return {
            "user_id": user_id,
            "role": role,
        }

    @app.get("/api/me")
    def me(user=Depends(current_user)):
        return user

    @app.get("/api/status")
    def status(user=Depends(current_user)):
        try:
            receiver = read_receiver_status(db_path)
        except sqlite3.Error:
            raise HTTPException(
                status_code=503,
                detail="Стан приймача недоступний",
            ) from None

        return {
            "api": "ready",
            "receiver": receiver,
        }

    def require_settings_permission(user, permission):
        # Only the separate localhost app injects this marker via a dependency
        # override. current_user never copies it from Telegram or request data.
        if user.get("_preview"):
            if permission not in PERMISSIONS[user["role"]]:
                raise HTTPException(403, "Недостатньо прав")
            return
        try:
            require_permission(
                db_path, user["user_id"], permission
            )
        except PermissionError:
            raise HTTPException(
                status_code=403,
                detail="Недостатньо прав",
            ) from None
        except sqlite3.Error:
            raise HTTPException(
                status_code=503,
                detail="База користувачів недоступна",
            ) from None

    @app.get("/api/corrections/draft")
    def get_correction_draft(
        fix_id: str = Query(pattern=r"^(?:db:[1-9][0-9]{0,17}|mem:[0-9a-f]{32})$"),
        user=Depends(current_user),
    ):
        require_settings_permission(user, "corrections.write")
        try:
            return load_edit_draft(db_path, fix_id)
        except LookupError:
            raise HTTPException(status_code=404, detail="Подію не знайдено") from None
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="База недоступна") from None

    @app.put("/api/corrections/draft")
    def save_correction_draft(
        payload: CorrectionDraftUpdate,
        user=Depends(current_user),
    ):
        require_settings_permission(user, "corrections.write")
        try:
            result = save_edit_draft(
                db_path,
                payload.fix_id,
                payload.expected_text,
                payload.corrected_text, actor_id=user["user_id"],
            )
            record_activity(db_path, user["user_id"], "correction", payload.fix_id,
                            {"from": payload.expected_text, "to": result.get("corrected_text"),
                             "changed": bool(result.get("text_changed"))})
            return result
        except PermissionError:
            raise HTTPException(status_code=403, detail="Недостатньо прав") from None
        except CorrectionConflict:
            raise HTTPException(
                status_code=409,
                detail="Текст уже змінено. Відкрий редактор знову.",
            ) from None
        except LookupError:
            raise HTTPException(status_code=404, detail="Подію не знайдено") from None
        except ValueError:
            raise HTTPException(status_code=422, detail="Некоректний текст") from None
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="База недоступна") from None

    # PUT, а не POST: CORS Mini App навмисно дозволяє лише GET і PUT.
    @app.put("/api/corrections/check")
    def check_correction_text(payload: TextCheck, user=Depends(current_user)):
        """Зауваження до оформлення правки (пробіли, цифри, «з», апостроф, назви словника)."""
        require_settings_permission(user, "corrections.write")
        from shared import daily_codes
        from shared.sqlite_connection import get_db
        from shared.text_check import check_with_db
        try:
            with get_db(db_path) as db:
                return check_with_db(db, payload.text, daily_codes.for_fix_id(db, payload.fix_id))
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="База недоступна") from None

    @app.put("/api/corrections/learning")
    def decide_correction_learning(
        payload: LearningDecision,
        user=Depends(current_user),
    ):
        require_settings_permission(user, "corrections.write")
        try:
            result = decide_learning(
                db_path, payload.fix_id, payload.expected_text,
                payload.original, payload.corrected, payload.decision,
                actor_id=user["user_id"],
            )
            record_activity(db_path, user["user_id"], "learning", payload.fix_id,
                            {"original": payload.original, "corrected": payload.corrected,
                             "decision": payload.decision})
            return result
        except PermissionError:
            raise HTTPException(status_code=403, detail="Недостатньо прав") from None
        except CorrectionConflict:
            raise HTTPException(status_code=409, detail="Текст уже змінено. Відкрий редактор знову.") from None
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except ValueError:
            raise HTTPException(status_code=422, detail="Некоректне рішення") from None
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="База недоступна") from None

    @app.get("/api/notifications/mode")
    def get_notification_mode(user=Depends(current_user)):
        """Особистий режим сповіщень поточного користувача."""
        require_settings_permission(user, "events.read")
        try:
            state = load_user_mode(db_path, user["user_id"])
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="Налаштування недоступні") from None
        if state is None:
            raise HTTPException(status_code=403, detail="Доступ заборонено")
        role, mode = state
        if user.get("_preview"):
            role = user["role"]
            from shared.user_notify_store import effective_mode
            mode = effective_mode(role, mode)
        return {"mode": mode, "allowed": allowed_modes(role)}

    @app.put("/api/notifications/mode")
    def update_notification_mode(
        payload: NotificationModeUpdate,
        user=Depends(current_user),
    ):
        require_settings_permission(user, "events.read")
        try:
            save_user_mode(db_path, user["user_id"], payload.mode)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from None
        except LookupError:
            raise HTTPException(status_code=403, detail="Доступ заборонено") from None
        except sqlite3.Error:
            raise HTTPException(
                status_code=503,
                detail="Не вдалося зберегти налаштування",
            ) from None

        record_activity(db_path, user["user_id"], "mode", payload.mode, {"via": "miniapp"})
        return {"mode": payload.mode, "allowed": allowed_modes(user["role"])}

    @app.get("/api/receiver/control")
    def get_receiver_control(user=Depends(current_user)):
        require_settings_permission(user, "audio.control")
        try:
            return read_pause_state(db_path)
        except sqlite3.Error:
            raise HTTPException(
                status_code=503,
                detail="Керування приймачем недоступне",
            ) from None

    @app.put("/api/receiver/control")
    def update_receiver_control(
        payload: ReceiverControlUpdate,
        user=Depends(current_user),
    ):
        require_settings_permission(user, "audio.control")

        try:
            result = set_pause_minutes(
                db_path,
                payload.minutes,
                expected_revision=payload.expected_revision,
            )
            record_activity(db_path, user["user_id"], "receiver", "", {"minutes": payload.minutes})
            return result
        except PauseVersionConflict:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Стан приймача змінився. "
                    "Оновіть дані перед повторною командою."
                ),
            ) from None
        except sqlite3.Error:
            raise HTTPException(
                status_code=503,
                detail="Не вдалося зберегти команду",
            ) from None

    app.state.current_user = current_user
    app.include_router(management_router(db_path, current_user, require_settings_permission, bot_token))
    return app
