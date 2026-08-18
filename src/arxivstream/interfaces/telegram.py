"""Async Telegram adapter; dependency remains optional."""

from __future__ import annotations

import importlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from arxivstream.agents.service import AgentService


def create_telegram_application(token: str, service: AgentService) -> Any:
    try:
        telegram_ext = importlib.import_module("telegram.ext")
    except ImportError as exc:
        raise RuntimeError("Install arxivstream[telegram] to enable Telegram") from exc

    async def start(update: Any, context: Any) -> None:
        del context
        if update.effective_message:
            await update.effective_message.reply_text("Send a research question.")

    async def ask(update: Any, context: Any) -> None:
        del context
        if not update.effective_message or not update.effective_message.text:
            return
        result = await service.ask(update.effective_message.text)
        await update.effective_message.reply_text(result.answer)

    app = telegram_ext.Application.builder().token(token).build()
    app.add_handler(telegram_ext.CommandHandler("start", start))
    app.add_handler(
        telegram_ext.MessageHandler(
            telegram_ext.filters.TEXT & ~telegram_ext.filters.COMMAND,
            ask,
        )
    )
    return app


@asynccontextmanager
async def telegram_lifecycle(token: str, service: AgentService) -> AsyncIterator[Any]:
    """Initialize polling and guarantee orderly Telegram shutdown."""
    application = create_telegram_application(token, service)
    await application.initialize()
    await application.start()
    if application.updater is not None:
        await application.updater.start_polling()
    try:
        yield application
    finally:
        if application.updater is not None:
            await application.updater.stop()
        await application.stop()
        await application.shutdown()
