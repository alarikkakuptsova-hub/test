from __future__ import annotations

from datetime import date, timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.config import config
from bot.services import sheets
from bot.services.reporting import parse_date_str
from bot.states import DigestCallback

router = Router()
STEP_COLUMN_MAP = sheets.STEP_COLUMN_MAP


async def send_morning_digest(bot) -> None:
    rows = await sheets.get_digest_rows()
    if not any(rows.values()):
        await bot.send_message(config.DIGEST_CHAT_ID, "Нет элементов для дайджеста")
        return

    text = _render_digest_text(rows)
    keyboard = _build_digest_keyboard(rows)
    await bot.send_message(config.DIGEST_CHAT_ID, text, reply_markup=keyboard)


@router.message(Command("digest"))
async def on_digest_command(message: Message) -> dict[str, str]:
    if not _is_admin(message):
        await message.answer("Нет доступа.")
        return {"status": "denied"}
    await send_morning_digest(message.bot)
    await message.answer("✅ Дайджест отправлен в рабочую группу.")
    return {"status": "sent"}


async def handle_done_callback(row: int, col: int) -> dict[str, int]:
    await sheets.mark_done(row, col)
    return {"row": row, "col": col}


async def handle_reschedule_callback(state: FSMContext, row: int, col: int) -> dict[str, int]:
    await state.set_state(DigestCallback.waiting_reschedule_date)
    await state.update_data(row=row, col=col)
    return {"row": row, "col": col}


async def apply_reschedule_date(state: FSMContext, date_str: str) -> dict[str, str]:
    data = await state.get_data()
    await sheets.write_next_step_date(data["row"], data["col"], date_str)
    await state.clear()
    return {"date": date_str}


async def handle_assign_callback(state: FSMContext, row: int) -> dict[str, int]:
    await state.set_state(DigestCallback.waiting_assign_step)
    await state.update_data(row=row)
    return {"row": row}


async def handle_assign_step(state: FSMContext, step_type: str) -> dict[str, int]:
    col = STEP_COLUMN_MAP[step_type]
    await state.set_state(DigestCallback.waiting_assign_date)
    await state.update_data(col=col, step_type=step_type)
    return {"col": col}


async def apply_assign_date(state: FSMContext, date_str: str) -> dict[str, str]:
    data = await state.get_data()
    await sheets.write_next_step_date(data["row"], data["col"], date_str)
    await state.clear()
    return {"date": date_str}


def _render_digest_text(rows: dict[str, list]) -> str:
    lines = ["📋 Дайджест на сегодня", ""]
    sections = [
        ("🔴 Просрочено", rows.get("overdue", [])),
        ("🟡 Сегодня", rows.get("today", [])),
        ("⚪ Без плана", rows.get("no_plan", [])),
    ]
    for title, items in sections:
        lines.append(f"{title} ({len(items)}):")
        if not items:
            lines.append("  —")
            lines.append("")
            continue
        for item in items:
            lines.append(f"  • {_digest_item_text(item)}")
        lines.append("")
    return "\n".join(lines).strip()


def _build_digest_keyboard(rows: dict[str, list]) -> InlineKeyboardMarkup:
    buttons = []
    for section_name in ("overdue", "today"):
        for item in rows.get(section_name, []):
            buttons.append(
                [
                    InlineKeyboardButton(text="✅ Выполнено", callback_data=f"done_{item['row']}_{item['col']}"),
                    InlineKeyboardButton(text="📅 Перенести", callback_data=f"reschedule_{item['row']}_{item['col']}"),
                ]
            )
    for item in rows.get("no_plan", []):
        buttons.append(
            [InlineKeyboardButton(text="📅 Назначить", callback_data=f"assign_{item['row']}")]
        )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _digest_item_text(item: dict) -> str:
    object_name = item.get("object_name") or "Без объекта"
    product_name = item.get("product_name") or f"строка {item['row']}"
    step_type = item.get("step_type")
    date_value = item.get("date")

    parts = [object_name, product_name]
    if step_type:
        parts.append(step_type)
    text = " — ".join(parts)
    if date_value:
        text = f"{text} ({date_value})"
    return text


def _step_type_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Счет+Договор", callback_data="step_Счет+Договор")],
            [InlineKeyboardButton(text="Монтаж", callback_data="step_Монтаж")],
            [InlineKeyboardButton(text="Другое", callback_data="step_Другое")],
        ]
    )


def _date_options_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="+3 дня", callback_data="date_+3"),
                InlineKeyboardButton(text="+7 дней", callback_data="date_+7"),
                InlineKeyboardButton(text="+14 дней", callback_data="date_+14"),
                InlineKeyboardButton(text="Своя дата", callback_data="date_custom"),
            ]
        ]
    )


@router.callback_query(F.data.startswith("done_"))
async def on_done_callback(callback: CallbackQuery) -> None:
    parts = callback.data.split("_")
    await handle_done_callback(int(parts[1]), int(parts[2]))
    await callback.answer("✅ Выполнено")


@router.callback_query(F.data.startswith("reschedule_"))
async def on_reschedule_callback(callback: CallbackQuery, state: FSMContext) -> None:
    parts = callback.data.split("_")
    await handle_reschedule_callback(state, int(parts[1]), int(parts[2]))
    await callback.message.answer("Выберите дату:", reply_markup=_date_options_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("date_"), DigestCallback.waiting_reschedule_date)
async def on_reschedule_date_button(callback: CallbackQuery, state: FSMContext) -> None:
    suffix = callback.data[5:]
    if suffix == "custom":
        await callback.answer()
        await callback.message.answer("Введите дату (ДД.ММ.ГГГГ):")
        return
    days = int(suffix.lstrip("+"))
    new_date = date.today() + timedelta(days=days)
    date_str = new_date.strftime("%d.%m.%Y")
    await apply_reschedule_date(state, date_str)
    await callback.message.answer(f"✅ Перенесено на {date_str}")
    await callback.answer()


@router.message(DigestCallback.waiting_reschedule_date)
async def on_reschedule_date_text(message: Message, state: FSMContext) -> None:
    date_str = (message.text or "").strip()
    if parse_date_str(date_str) is None:
        await message.answer("❌ Неверный формат. Используйте ДД.ММ.ГГГГ")
        return
    await apply_reschedule_date(state, date_str)
    await message.answer(f"✅ Перенесено на {date_str}")


@router.callback_query(F.data.startswith("assign_"))
async def on_assign_callback(callback: CallbackQuery, state: FSMContext) -> None:
    parts = callback.data.split("_")
    row = int(parts[1])
    await handle_assign_callback(state, row)
    await callback.message.answer("Выберите тип шага:", reply_markup=_step_type_keyboard())
    await callback.answer()


@router.callback_query(F.data.startswith("step_"), DigestCallback.waiting_assign_step)
async def on_assign_step_callback(callback: CallbackQuery, state: FSMContext) -> None:
    step_type = callback.data[5:]
    if step_type not in STEP_COLUMN_MAP:
        await callback.answer("Неизвестный тип шага")
        return
    await handle_assign_step(state, step_type)
    await callback.message.answer("Введите дату (ДД.ММ.ГГГГ):")
    await callback.answer()


@router.message(DigestCallback.waiting_assign_date)
async def on_assign_date(message: Message, state: FSMContext) -> None:
    date_str = (message.text or "").strip()
    if parse_date_str(date_str) is None:
        await message.answer("❌ Неверный формат. Используйте ДД.ММ.ГГГГ")
        return
    await apply_assign_date(state, date_str)
    await message.answer(f"✅ Назначено на {date_str}")


def _is_admin(message: Message) -> bool:
    user = getattr(message, "from_user", None)
    return user is not None and int(user.id) == config.ADMIN_TELEGRAM_ID
