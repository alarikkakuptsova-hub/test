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


async def send_morning_digest(bot) -> None:
    rows = await sheets.get_digest_rows()
    if not any(rows.values()):
        await bot.send_message(config.DIGEST_CHAT_ID, "Нет задач на сегодня и просроченных задач")
        return

    await _send_morning_digest_chunks(bot, rows)


async def send_evening_digest(bot) -> None:
    rows = await sheets.get_done_today_rows()
    if not rows:
        await bot.send_message(config.DIGEST_CHAT_ID, "За сегодня выполненных задач не отмечено")
        return
    for chunk in _chunk_items(rows, 20):
        await bot.send_message(config.DIGEST_CHAT_ID, _render_done_today_text(chunk))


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


def _render_digest_text(rows: dict[str, list]) -> str:
    lines = ["📋 Задачи на сегодня", ""]
    sections = [
        ("🔴 Просрочено", rows.get("overdue", [])),
        ("🟡 Сегодня", rows.get("today", [])),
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


def _render_done_today_text(rows: list) -> str:
    lines = ["📋 Сделано сегодня", ""]
    for item in rows:
        lines.append(f"  • {_digest_item_text(item)}")
    return "\n".join(lines).strip()


async def _send_morning_digest_chunks(bot, rows: dict[str, list]) -> None:
    overdue = rows.get("overdue", [])
    today = rows.get("today", [])
    await bot.send_message(
        config.DIGEST_CHAT_ID,
        f"📋 Задачи на сегодня\n\n🔴 Просрочено: {len(overdue)}\n🟡 Сегодня: {len(today)}",
    )

    sections = [
        ("🔴 Просрочено", overdue),
        ("🟡 Сегодня", today),
    ]
    for title, items in sections:
        if not items:
            continue
        for index, chunk in enumerate(_chunk_items(items, 4), start=1):
            text = _render_digest_chunk_text(title, chunk, index, len(items))
            keyboard = _build_digest_keyboard_for_items(chunk, start_number=(index - 1) * 4 + 1)
            await bot.send_message(config.DIGEST_CHAT_ID, text, reply_markup=keyboard)


def _render_digest_chunk_text(title: str, items: list, chunk_index: int, total_count: int) -> str:
    lines = [f"{title} — часть {chunk_index} ({total_count} всего)", ""]
    start_number = (chunk_index - 1) * 4 + 1
    for offset, item in enumerate(items, start=start_number):
        lines.append(f"{offset}. {_digest_item_text(item)}")
        lines.append("")
    return "\n".join(lines).strip()


def _chunk_items(items: list, size: int) -> list[list]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def _build_digest_keyboard(rows: dict[str, list]) -> InlineKeyboardMarkup:
    buttons = []
    for section_name in ("overdue", "today"):
        for item in rows.get(section_name, []):
            buttons.extend(_digest_item_buttons(item))
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _build_digest_keyboard_for_items(items: list, start_number: int = 1) -> InlineKeyboardMarkup:
    buttons = []
    for offset, item in enumerate(items, start=start_number):
        buttons.extend(_digest_item_buttons(item, offset))
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _digest_item_buttons(item: dict, number: int | None = None) -> list[list[InlineKeyboardButton]]:
    row = item["row"]
    col = item["col"]
    prefix = f"{number}. " if number is not None else ""
    return [
        [
            InlineKeyboardButton(text=f"✅ {prefix}Выполнено", callback_data=f"done_{row}_{col}"),
            InlineKeyboardButton(text=f"📅 {prefix}Перенести", callback_data=f"reschedule_{row}_{col}"),
        ]
    ]


def _digest_item_text(item: dict) -> str:
    object_name = item.get("object_name") or "Без объекта"
    contractor_name = item.get("contractor_name")
    product_name = item.get("product_name") or f"строка {item['row']}"
    step_type = item.get("step_type")
    date_value = item.get("date")
    status = item.get("status")

    parts = [object_name]
    if contractor_name:
        parts.append(contractor_name)
    parts.append(product_name)
    if step_type:
        parts.append(step_type)
    text = " — ".join(parts)
    if date_value:
        text = f"{text} ({date_value})"
    if status and status != "Без статуса":
        text = f"{text}, {status}"
    return text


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


def _is_admin(message: Message) -> bool:
    user = getattr(message, "from_user", None)
    return user is not None and int(user.id) == config.ADMIN_TELEGRAM_ID
