from __future__ import annotations

from datetime import datetime, timedelta

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import Message

from bot import db
from bot.config import config

router = Router()

ACCESS_DENIED_TEXT = "Нет доступа."
ADDUSER_USAGE_TEXT = "❌ Укажите ID и имя одной строкой:\n/adduser 123456789 Иван Иванов"
REMOVEUSER_USAGE_TEXT = "❌ Укажите ID пользователя:\n/removeuser 123456789"
RECOVERED_TEXT = "✅ Проблема устранена. Можете повторить заявку."


@router.message(Command("adduser"))
async def handle_adduser(message: Message) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    parts = (message.text or "").split(maxsplit=2)
    if len(parts) != 3:
        await message.answer(ADDUSER_USAGE_TEXT)
        return {"status": "invalid_usage"}

    try:
        telegram_id = int(parts[1])
    except ValueError:
        await message.answer("❌ telegram_id должен быть числом")
        return {"status": "invalid_usage"}

    name = parts[2].strip()
    if not name:
        await message.answer(ADDUSER_USAGE_TEXT)
        return {"status": "invalid_usage"}

    await db.add_user(telegram_id, name)
    await message.answer(f"✅ Пользователь добавлен: {name}")
    return {"status": "added", "telegram_id": telegram_id, "name": name}


@router.message(Command("removeuser"))
async def handle_removeuser(message: Message) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer(REMOVEUSER_USAGE_TEXT)
        return {"status": "invalid_usage"}

    try:
        telegram_id = int(parts[1])
    except ValueError:
        await message.answer("❌ telegram_id должен быть числом")
        return {"status": "invalid_usage"}

    await db.remove_user(telegram_id)
    await message.answer("✅ Пользователь удалён")
    return {"status": "removed", "telegram_id": telegram_id}


@router.message(Command("listusers"))
async def handle_listusers(message: Message) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    users = await db.get_all_users()
    if not users:
        await message.answer("Нет авторизованных пользователей")
        return {"status": "empty", "count": 0}

    lines = [f"👥 Пользователи бота ({len(users)}):"]
    for user in users:
        lines.append(f"  • {user['name']} (ID: {user['telegram_id']})")
    text = "\n".join(lines)
    await message.answer(text)
    return {"status": "listed", "count": len(users)}


@router.message(Command("recover"))
async def handle_recover(message: Message, bot: Bot) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    since = datetime.now() - timedelta(hours=2)
    failures = await db.get_unrecovered_failures(since)
    if not failures:
        await message.answer("Нет активных ошибок")
        return {"status": "empty", "count": 0}

    notified_users: set[int] = set()
    recovered = 0
    for failure in failures:
        await db.mark_recovered(int(failure["id"]))
        user_id = int(failure["user_id"])
        await bot.send_message(user_id, RECOVERED_TEXT)
        notified_users.add(user_id)
        recovered += 1

    await message.answer(f"Уведомлено: {len(notified_users)} пользователей")
    return {"status": "recovered", "count": len(notified_users), "failures": recovered}


async def _ensure_admin(message) -> bool:
    user = getattr(message, "from_user", None)
    if user is None or int(user.id) != config.ADMIN_TELEGRAM_ID:
        await message.answer(ACCESS_DENIED_TEXT)
        return False
    return True
