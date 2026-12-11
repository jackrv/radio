"""Майстер першого ввімкнення: стан кроків (лише читання; дії кроків — окремо)."""
from fastapi import Depends

from shared.paths import root_of


def register(app, ctx):
    @app.get("/api/setup")
    def setup_status(admin=Depends(ctx.actor)):
        from server.setup_status import collect
        token = "" if ctx.bot_token == "local-preview" else ctx.bot_token
        return collect(root_of(ctx.db_path), ctx.db_path, token)
