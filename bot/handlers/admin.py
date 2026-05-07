from __future__ import annotations

from datetime import datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import db
from bot.config import config
from bot.middleware import error_category_label
from bot.services import reporting

router = Router()

ACCESS_DENIED_TEXT = "Нет доступа."
RECOVERED_TEXT = "✅ Проблема устранена. Можете повторить заявку."

_pending: dict[int, str] = {}


@router.message(Command("removeuser"))
async def handle_removeuser(message: Message) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1:
        try:
            telegram_id = int(parts[1].strip())
        except ValueError:
            await message.answer("telegram_id должен быть числом.")
            return {"status": "invalid_id"}
        if telegram_id == config.ADMIN_TELEGRAM_ID:
            await message.answer("Администратора нельзя удалить из whitelist.")
            return {"status": "admin_protected"}
        await db.remove_user(telegram_id)
        await message.answer(f"Пользователь {telegram_id} удалён из whitelist.")
        return {"status": "removed", "telegram_id": telegram_id}

    users = await db.get_all_users()
    if not users:
        await message.answer("Нет авторизованных пользователей")
        return {"status": "empty", "count": 0}

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"❌ {user['name']}", callback_data=f"remove:{user['telegram_id']}")]
        for user in users
    ])
    await message.answer("Выберите пользователя для удаления:", reply_markup=keyboard)
    return {"status": "listed", "count": len(users)}


@router.message(Command("adduser"))
async def handle_adduser(message: Message) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Формат: /adduser <telegram_id> <name>")
        return {"status": "invalid_format"}

    try:
        telegram_id = int(parts[1])
    except ValueError:
        await message.answer("telegram_id должен быть числом.")
        return {"status": "invalid_id"}

    name = parts[2].strip()
    if not name:
        await message.answer("Укажите имя пользователя.")
        return {"status": "invalid_name"}

    await db.add_user(telegram_id, name)
    await message.answer(f"Пользователь {name} ({telegram_id}) добавлен в whitelist.")
    return {"status": "added", "telegram_id": telegram_id, "name": name}


@router.callback_query(F.data.startswith("remove:"))
async def handle_remove_callback(callback: CallbackQuery) -> dict[str, object]:
    user_id = int(callback.data.split(":", 1)[1])
    await db.remove_user(user_id)
    await callback.message.edit_text(f"✅ Пользователь удалён (ID: {user_id})")
    await callback.answer("Удалён")
    return {"status": "removed", "telegram_id": user_id}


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


@router.message(Command("errors"))
async def handle_errors(message: Message) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    since = datetime.now() - timedelta(hours=24)
    rows = await db.get_failure_summary(since)
    if not rows:
        await message.answer("Ошибок за последние 24 часа нет")
        return {"status": "empty", "count": 0}

    grouped: dict[str, int] = {}
    for row in rows:
        label = error_category_label(row.get("error_type"))
        grouped[label] = grouped.get(label, 0) + int(row["count"])

    lines = ["Ошибки за последние 24 часа:"]
    for label, count in sorted(grouped.items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"- {label}: {count}")
    await message.answer("\n".join(lines))
    return {"status": "listed", "count": sum(grouped.values()), "categories": grouped}


@router.message(Command("stats"))
async def handle_stats(message: Message) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    days = _parse_stats_days(message.text or "")
    text = await reporting.generate_stats(days)
    await message.answer(text)
    return {"status": "sent", "days": days}


@router.message(Command("getaccess"))
async def handle_getaccess(message: Message) -> dict[str, object]:
    user = message.from_user
    user_id = int(user.id)

    if await db.is_user_allowed(user_id):
        await message.answer("✅ У вас уже есть доступ.")
        return {"status": "already_allowed"}

    name = user.full_name or f"User {user_id}"
    username = f"@{user.username}" if user.username else "без username"
    _pending[user_id] = name

    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Разрешить", callback_data=f"access:approve:{user_id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"access:deny:{user_id}"),
    ]])
    text = f"🔔 Запрос доступа:\nИмя: {name}\nUsername: {username}\nID: {user_id}"

    await message.bot.send_message(config.ADMIN_TELEGRAM_ID, text, reply_markup=keyboard)
    await message.answer("✅ Запрос отправлен администратору. Ожидайте.")
    return {"status": "requested", "user_id": user_id}


@router.callback_query(F.data.startswith("access:"))
async def handle_access_callback(callback: CallbackQuery) -> dict[str, object]:
    parts = callback.data.split(":", 2)
    action, user_id = parts[1], int(parts[2])
    name = _pending.pop(user_id, f"User {user_id}")

    if action == "approve":
        await db.add_user(user_id, name)
        await callback.bot.send_message(user_id, "✅ Доступ разрешён. Можете отправлять заявки.")
        await callback.message.edit_text(f"✅ Разрешён: {name} (ID: {user_id})")
        await callback.answer("Доступ разрешён")
        return {"status": "approved", "user_id": user_id}

    await callback.bot.send_message(user_id, "❌ В доступе отказано.")
    await callback.message.edit_text(f"❌ Отклонён: {name} (ID: {user_id})")
    await callback.answer("Отклонено")
    return {"status": "denied", "user_id": user_id}


async def _ensure_admin(message) -> bool:
    user = getattr(message, "from_user", None)
    if user is None or int(user.id) != config.ADMIN_TELEGRAM_ID:
        await message.answer(ACCESS_DENIED_TEXT)
        return False
    return True


def _parse_stats_days(text: str) -> int:
    parts = text.split()
    if len(parts) < 2:
        return 7
    try:
        days = int(parts[1])
    except ValueError:
        return 7
    return min(max(days, 1), 90)
