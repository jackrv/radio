"""Майстер першого ввімкнення: стан кроків і дії кроку Telegram."""
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from shared.paths import root_of

BOT_UNIT = "radio345-asr"   # бот працює в службі розпізнавання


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
        from shared.bot_settings import save_token, token_source, valid_token
        token = payload.token.strip()
        if not valid_token(token):
            raise HTTPException(400, "Це не схоже на токен BotFather: число, двокрапка, довгий ключ")
        bot = telegram_get_me(token)
        if token_source(ctx.db_path) == "env":
            raise HTTPException(409, "Токен уже задано в .env на Pi, і він важливіший: приберіть рядок TELEGRAM_BOT_TOKEN з .env")
        save_token(ctx.db_path, token)
        return {**bot, "restarted": restart_bot()}

    @app.post("/api/setup/telegram/claim")
    def telegram_claim(admin=Depends(ctx.actor)):
        from server.dictionary_setup import has_active_admin
        from shared.bot_settings import bot_token, new_claim
        if has_active_admin(ctx.db_path):
            raise HTTPException(409, "Адміністратор уже є")
        token = bot_token(ctx.db_path)
        if not token:
            raise HTTPException(409, "Спершу збережіть токен бота")
        bot = telegram_get_me(token)
        code = new_claim(ctx.db_path)
        return {**bot, "link": f"https://t.me/{bot['username']}?start={code}"}
