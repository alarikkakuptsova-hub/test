from __future__ import annotations

import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from aiogram import Bot, F, Router

logger = logging.getLogger(__name__)
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import db
from bot.config import config
from bot.services import contacts, excel, llm, sheets, stt, yougile
from bot.services.sheets import STEP_COLUMN_MAP
from bot.states import IntakeForm

router = Router()

RETRY_BUTTON_TEXT = "🔄 Повторить незавершённые шаги"

PARAM_QUESTION: dict[str, str] = {
    "object_name": "Для какого объекта расчёт? (название ЖК или объекта)",
    "quantity": "Какое количество единиц?",
}


def _question_for(param_name: str) -> str:
    return PARAM_QUESTION.get(param_name, f"Укажите: {param_name}")


async def start_intake_flow(
    user_id: int,
    text: str,
    state: FSMContext,
    drawing_path: str | None = None,
) -> dict[str, Any]:
    request_id = await db.create_request(user_id=user_id)
    try:
        extracted = await llm.extract_params(text, product_type=None)
    except Exception:
        await db.log_failure(user_id, request_id, "llm")
        await db.update_request(request_id, "error", error_type="llm")
        return {"status": "error", "error_type": "llm", "request_id": request_id, "retry_action": RETRY_BUTTON_TEXT}

    if extracted["product_type"] is None:
        await db.update_request(request_id, "completed", product_type=None)
        return {"status": "nonstandard", "request_id": request_id}

    missing = list(extracted["missing"])
    if not extracted.get("object_name"):
        missing.append("object_name")
    if not extracted.get("quantity"):
        missing.append("quantity")

    await state.update_data(
        request_id=request_id,
        product_type=extracted["product_type"],
        params=extracted["params"],
        missing=missing,
        client_name=extracted.get("client_name"),
        client_phone=extracted.get("client_phone"),
        object_name=extracted.get("object_name"),
        quantity=extracted.get("quantity"),
        retry_counts={},
        drawing_path=drawing_path,
        state_updated_at=time.time(),
    )

    if missing:
        return {"status": "need_params", "missing": missing}

    return await continue_after_params(user_id, state)


async def continue_after_params(user_id: int, state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    contact_name = data.get("client_name") or "Клиент"
    contact_phone = data.get("client_phone")
    object_name = data.get("object_name") or "Объект не указан"
    quantity = data.get("quantity")
    product_type = data["product_type"]
    params = data["params"]
    drawing_path = data.get("drawing_path")
    request_id = int(data["request_id"])

    if not llm.is_material_supported(product_type, params):
        material = params.get("материал", "")
        await db.update_request(request_id, "completed", product_type=product_type)
        await state.clear()
        return {"status": "unsupported_material", "material": material}

    contact = await contacts.search_contact(contact_name)
    if contact is None:
        contact_id = await contacts.create_contact(contact_name, contact_phone)
    else:
        contact_id = int(contact["id"])

    await state.update_data(contact_id=contact_id)

    pdf_path = str(Path(config.DATA_DIR) / "temp" / f"request-{request_id}.pdf")
    step_result = await _run_step(user_id, request_id, "excel", excel.fill_and_export, product_type, params, drawing_path, pdf_path)
    if step_result is not None:
        return step_result

    row_result = await _run_step(user_id, request_id, "sheets", sheets.write_kp_date, object_name, contact_name, product_type, params)
    if isinstance(row_result, dict):
        return row_result
    row = int(row_result)
    await state.update_data(contact_row=row)

    step_result = await _run_step(user_id, request_id, "yougile", yougile.create_card, product_type, contact_name, object_name, params)
    if isinstance(step_result, dict):
        return step_result

    await db.update_request(request_id, "completed", product_type=product_type, contact_id=contact_id)
    return {"status": "completed", "request_id": request_id, "pdf_path": pdf_path, "row": row}


async def answer_missing_param(state: FSMContext, answer: str) -> dict[str, Any]:
    data = await state.get_data()
    missing = list(data.get("missing", []))
    params = dict(data.get("params", {}))
    retry_counts = dict(data.get("retry_counts", {}))

    if not missing:
        return {"status": "ready"}

    param_name = missing[0]
    retry_counts[param_name] = retry_counts.get(param_name, 0) + 1
    missing.pop(0)

    extra: dict[str, Any] = {}
    if param_name == "object_name":
        extra["object_name"] = answer
    elif param_name == "quantity":
        extra["quantity"] = answer
    else:
        params[param_name] = answer

    await state.update_data(
        params=params,
        missing=missing,
        retry_counts=retry_counts,
        state_updated_at=time.time(),
        **extra,
    )
    return {"status": "ready" if not missing else "need_params", "missing": missing, "params": params}


async def handle_drawing_without_text(state: FSMContext, drawing_path: str) -> dict[str, Any]:
    await state.set_state(IntakeForm.waiting_drawing)
    await state.update_data(drawing_path=drawing_path, state_updated_at=time.time())
    return {"status": "pending_drawing", "drawing_path": drawing_path}


async def cancel_flow(state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    request_id = data.get("request_id")
    if request_id is not None:
        await db.update_request(int(request_id), "cancelled_manual")
    await state.clear()
    return {"status": "cancelled_manual", "request_id": request_id}


async def _run_step(user_id: int, request_id: int, error_type: str, func, *args) -> Any:
    try:
        return await func(*args)
    except Exception:
        logger.exception("Step '%s' failed for request_id=%s user_id=%s", error_type, request_id, user_id)
        await db.log_failure(user_id, request_id, error_type)
        await db.update_request(request_id, "error", error_type=error_type)
        return {
            "status": "error",
            "error_type": error_type,
            "request_id": request_id,
            "retry_action": RETRY_BUTTON_TEXT,
        }


async def _send_intake_response(message: Message, result: dict) -> None:
    status = result.get("status")
    if status == "unsupported_material":
        material = result.get("material", "")
        await message.answer(
            f"⚠️ Материал «{material}» мы не производим.\n"
            "Работаем только с чёрным металлом и оцинкованным.\n"
            "Уточните материал и отправьте заявку заново."
        )
    elif status == "nonstandard":
        await message.answer("⚠️ Нестандартный запрос. Администратор уведомлён.")
    elif status == "need_params":
        missing = result.get("missing", [])
        if missing:
            await message.answer(_question_for(missing[0]))
    elif status == "completed":
        await message.answer("✅ Заявка принята.")
    elif status == "error":
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=RETRY_BUTTON_TEXT, callback_data="retry")
        ]])
        await message.answer("❌ Ошибка при обработке. Администратор уведомлён.", reply_markup=kb)


@router.message(Command("cancel"))
async def on_cancel(message: Message, state: FSMContext) -> None:
    await cancel_flow(state)
    await message.answer("❌ Заявка отменена.")


@router.message(IntakeForm.waiting_params, F.text)
async def on_waiting_param(message: Message, state: FSMContext) -> None:
    result = await answer_missing_param(state, message.text or "")
    if result["status"] == "need_params" and result.get("missing"):
        await message.answer(_question_for(result["missing"][0]))
    else:
        final = await continue_after_params(message.from_user.id, state)
        await _send_intake_response(message, final)


@router.message(IntakeForm.waiting_drawing, F.text)
async def on_drawing_description(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    drawing_path = data.get("drawing_path")
    await state.clear()
    result = await start_intake_flow(message.from_user.id, message.text or "", state, drawing_path=drawing_path)
    await _send_intake_response(message, result)


@router.message(F.voice, StateFilter(None))
async def on_voice(message: Message, bot: Bot, state: FSMContext) -> None:
    file_info = await bot.get_file(message.voice.file_id)
    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
        tmp_path = tmp.name
    await bot.download_file(file_info.file_path, destination=tmp_path)
    try:
        text = await stt.transcribe(tmp_path)
    finally:
        os.unlink(tmp_path)
    result = await start_intake_flow(message.from_user.id, text, state)
    await _send_intake_response(message, result)


@router.message(F.photo, StateFilter(None))
async def on_photo(message: Message, bot: Bot, state: FSMContext) -> None:
    photo = message.photo[-1]
    file_info = await bot.get_file(photo.file_id)
    tmp_path = str(Path(config.DATA_DIR) / "temp" / f"drawing-{message.from_user.id}.jpg")
    await bot.download_file(file_info.file_path, destination=tmp_path)
    await handle_drawing_without_text(state, tmp_path)
    await message.answer("📎 Чертёж получен. Опишите заявку текстом.")


@router.message(F.text & ~F.text.startswith("/"), StateFilter(None))
async def on_text(message: Message, state: FSMContext) -> None:
    result = await start_intake_flow(message.from_user.id, message.text or "", state)
    await _send_intake_response(message, result)
