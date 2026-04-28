from __future__ import annotations

from datetime import date, timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.config import config
from bot.handlers.admin import ACCESS_DENIED_TEXT
from bot.services import reporting
from bot.states import ReportState

router = Router()

PERIOD_KEYBOARD = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="Сегодня", callback_data="report:today")],
    [InlineKeyboardButton(text="Эта неделя", callback_data="report:week")],
    [InlineKeyboardButton(text="Этот месяц", callback_data="report:month")],
    [InlineKeyboardButton(text="Произвольный период", callback_data="report:custom")],
])

CUSTOM_PERIOD_PROMPT = "Введите период в формате:\nДД.ММ.ГГГГ ДД.ММ.ГГГГ"
CUSTOM_PERIOD_ERROR = "❌ Неверный формат. Введите: 01.04.2026 30.04.2026"


@router.message(Command("report"))
async def handle_report(message: Message) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}
    await message.answer("Выберите период:", reply_markup=PERIOD_KEYBOARD)
    return {"status": "keyboard_shown"}


@router.callback_query(F.data.startswith("report:"))
async def handle_report_callback(callback: CallbackQuery, state: FSMContext) -> dict[str, object]:
    user = getattr(callback, "from_user", None)
    if user is None or int(user.id) != config.ADMIN_TELEGRAM_ID:
        await callback.answer("Нет доступа.", show_alert=True)
        return {"status": "denied"}

    period = callback.data.split(":", 1)[1]
    today = date.today()

    if period == "today":
        date_from = date_to = today
    elif period == "week":
        date_from = today - timedelta(days=today.weekday())
        date_to = today
    elif period == "month":
        date_from = today.replace(day=1)
        date_to = today
    elif period == "custom":
        await state.set_state(ReportState.waiting_dates)
        await callback.message.answer(CUSTOM_PERIOD_PROMPT)
        await callback.answer()
        return {"status": "waiting_custom"}
    else:
        await callback.answer()
        return {"status": "unknown_period"}

    text = await reporting.generate_report(date_from, date_to)
    await callback.message.answer(text)
    await callback.answer()
    return {"status": "sent", "period": period}


@router.message(ReportState.waiting_dates)
async def handle_report_custom_dates(message: Message, state: FSMContext) -> dict[str, object]:
    if not await _ensure_admin(message):
        return {"status": "denied"}

    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer(CUSTOM_PERIOD_ERROR)
        return {"status": "invalid_format"}

    date_from = reporting.parse_date_str(parts[0])
    date_to = reporting.parse_date_str(parts[1])
    if date_from is None or date_to is None:
        await message.answer(CUSTOM_PERIOD_ERROR)
        return {"status": "invalid_dates"}

    await state.clear()
    text = await reporting.generate_report(date_from, date_to)
    await message.answer(text)
    return {"status": "sent", "date_from": parts[0], "date_to": parts[1]}


async def _ensure_admin(message) -> bool:
    user = getattr(message, "from_user", None)
    if user is None or int(user.id) != config.ADMIN_TELEGRAM_ID:
        await message.answer(ACCESS_DENIED_TEXT)
        return False
    return True
