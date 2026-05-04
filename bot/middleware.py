from __future__ import annotations

import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware

from bot import db
from bot.config import config

TTL_SECONDS = 1800
ACCESS_DENIED_TEXT = "Нет доступа."
TTL_EXPIRED_TEXT = "Время ожидания истекло, заявка отменена. Начните снова."


class WhitelistMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Any, dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None)
        if from_user is None:
            return await handler(event, data)

        user_id = int(from_user.id)
        if user_id == config.ADMIN_TELEGRAM_ID or await db.is_user_allowed(user_id):
            return await handler(event, data)

        text = getattr(event, "text", "") or ""
        command = text.split()[0].split("@")[0] if text.startswith("/") else ""
        if command in {"/start", "/getaccess"}:
            return await handler(event, data)

        await _answer_event(event, ACCESS_DENIED_TEXT)
        return None


class FSMTTLMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Any, dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: dict[str, Any],
    ) -> Any:
        state = data.get("state")
        if state is None:
            return await handler(event, data)

        state_data = await state.get_data()
        updated_at = state_data.get("state_updated_at")
        now = time.time()

        if updated_at is not None and now - float(updated_at) > TTL_SECONDS:
            request_id = state_data.get("request_id")
            if request_id is not None:
                await db.update_request(int(request_id), "cancelled_timeout")
            await state.clear()
            await _answer_event(event, TTL_EXPIRED_TEXT)
            return None

        await state.update_data(state_updated_at=now)
        return await handler(event, data)


async def _answer_event(event: Any, text: str) -> None:
    if hasattr(event, "answer"):
        await event.answer(text)
        return

    if getattr(event, "message", None) is not None and hasattr(event.message, "answer"):
        await event.message.answer(text)
