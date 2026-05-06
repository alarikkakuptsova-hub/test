from __future__ import annotations

import logging
import os
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    Document,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot import db
from bot.config import config
from bot.services import contacts, excel, llm, sheets, stt, yougile
from bot.services.reporting import parse_date_str
from bot.states import IntakeForm

logger = logging.getLogger(__name__)

router = Router()

RETRY_BUTTON_TEXT = "Повторить незавершённые шаги"
DEFAULTS_SEPARATOR_TEXT = "Изменить значения"
CALCULATING_TEXT = "Рассчитываю, подождите..."
STT_TOO_SHORT_TEXT = "Не расслышал, повторите или напишите текстом."
STT_MIN_LENGTH = 10
LLM_PROCESSING_TEXT = f"⏳ Обрабатываю Ваш запрос. На размышление потрачу до {llm.OLLAMA_TIMEOUT // 60} мин."
BALCONY_ROUTING_NOTICE = (
    "ℹ️ Длина больше 4000 мм, поэтому я заменил продукт на "
    f"«{llm.PRODUCT_SMOKE_PASSAGES}» и использую соответствующий расчёт."
)

PARAM_QUESTION: dict[str, str] = {
    "object_name": "Для какого объекта расчёт? Укажите название ЖК или объекта.",
    "quantity": "Укажите количество изделий.",
    "client_name": "Укажите имя клиента или название компании.",
    "client_phone": "Укажите телефон клиента.",
    "delivery_date": "Укажите желаемую дату поставки на объект в формате ДД.ММ.ГГГГ.",
    "delivery_city": "Укажите город поставки.",
    "длина": "Укажите длину ограждения в мм.",
}

BALCONY_DEFAULT_HEIGHT = "1250"
BALCONY_DEFAULT_COLOR = "9005"


def _question_for(param_name: str) -> str:
    return PARAM_QUESTION.get(param_name, f"Укажите: {param_name}")


def _field_label(param_name: str) -> str:
    labels = {
        "object_name": "Объект",
        "client_name": "Клиент",
        "client_phone": "Телефон",
        "delivery_date": "Желаемая дата поставки",
        "delivery_city": "Город поставки",
        "quantity": "Количество",
        "длина": "Длина",
        "высота_общая": "Высота общая",
        "цвет": "Цвет",
        "количество": "Количество",
    }
    return labels.get(param_name, param_name)


def _render_missing_prompt(missing: list[str]) -> str:
    unique_missing = list(dict.fromkeys(missing))
    if len(unique_missing) == 1:
        return _question_for(unique_missing[0])

    lines = ["Нужно уточнить несколько данных для расчёта:"]
    for item in unique_missing:
        lines.append(f"- {_field_label(item)}")

    example_parts: list[str] = []
    for item in unique_missing:
        if item == "object_name":
            example_parts.append("Объект: ЖК Пример")
        elif item == "client_name":
            example_parts.append("Клиент: ООО Пример")
        elif item == "client_phone":
            example_parts.append("Телефон: +79991234567")
        elif item == "delivery_date":
            example_parts.append("Желаемая дата поставки: 20.05.2026")
        elif item == "delivery_city":
            example_parts.append("Город поставки: Хабаровск")
        elif item == "quantity":
            example_parts.append("Количество: 5")
        elif item == "длина":
            example_parts.append("Длина: 2000")

    lines.append("")
    lines.append("Можете ответить одним сообщением или голосом, например:")
    lines.extend(example_parts)
    return "\n".join(lines)


def _is_balcony_flow(data: dict[str, Any]) -> bool:
    return data.get("product_type") == llm.PRODUCT_BALCONIES


def _is_railing_flow(data: dict[str, Any]) -> bool:
    return data.get("product_type") in (llm.PRODUCT_BALCONIES, llm.PRODUCT_SMOKE_PASSAGES)


def _apply_balcony_length_routing(data: dict[str, Any]) -> str:
    """If product is balcony and length > 4000mm, reroute to smoke passages product."""
    product_type = data.get("product_type")
    if product_type != llm.PRODUCT_BALCONIES:
        return product_type
    length_raw = data.get("params", {}).get("длина")
    if not length_raw:
        return product_type
    length_mm = llm.normalize_length_to_mm(str(length_raw))
    if length_mm is None:
        return product_type
    return llm.resolve_balcony_product_by_length(length_mm)


def _missing_for_confirmation(data: dict[str, Any]) -> list[str]:
    return llm._merge_missing_fields(
        {
            "product_type": data.get("product_type"),
            "params": data.get("params") or {},
            "missing": data.get("missing") or [],
            "client_name": data.get("client_name"),
            "object_name": data.get("object_name"),
            "quantity": data.get("quantity"),
            "delivery_date": data.get("delivery_date"),
            "delivery_city": data.get("delivery_city"),
        }
    )


def _build_defaults_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Оставить по умолчанию", callback_data="defaults_keep")],
            [InlineKeyboardButton(text=DEFAULTS_SEPARATOR_TEXT, callback_data="defaults_noop")],
            [
                InlineKeyboardButton(text="Высоту", callback_data="defaults_change_height"),
                InlineKeyboardButton(text="Цвет", callback_data="defaults_change_color"),
                InlineKeyboardButton(text="Оба", callback_data="defaults_change_both"),
            ],
        ]
    )


def _normalize_color_value(value: str) -> str:
    normalized = value.strip()
    lowered = normalized.casefold()
    if "9005" in normalized or "черн" in lowered or "чёрн" in lowered:
        return BALCONY_DEFAULT_COLOR
    digits = "".join(ch for ch in normalized if ch.isdigit())
    return digits or normalized


def _build_order_meta(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "object_name": data.get("object_name"),
        "client_name": data.get("client_name"),
        "client_phone": data.get("client_phone"),
        "delivery_date": data.get("delivery_date"),
        "delivery_city": data.get("delivery_city"),
    }


def _apply_contextual_missing_hints(
    answer: str,
    missing: list[str],
    data: dict[str, Any],
    params: dict[str, Any],
) -> bool:
    progress_made = False
    stripped = answer.strip(" .,\n\t")

    if "delivery_date" in missing and not data.get("delivery_date"):
        delivery_date = llm._extract_delivery_date(answer)
        if delivery_date:
            data["delivery_date"] = delivery_date
            progress_made = True

    if "delivery_city" in missing and not data.get("delivery_city"):
        delivery_city = llm._extract_delivery_city(answer)
        if not delivery_city and _looks_like_city_only_answer(stripped, missing):
            delivery_city = stripped
        if delivery_city:
            data["delivery_city"] = delivery_city
            progress_made = True

    if "client_name" in missing and not data.get("client_name"):
        client_name = llm._extract_client_name(answer)
        if client_name:
            data["client_name"] = client_name
            progress_made = True

    if "object_name" in missing and not data.get("object_name"):
        object_name = llm._extract_object_name(answer)
        if object_name:
            data["object_name"] = object_name
            progress_made = True

    if "quantity" in missing and not data.get("quantity"):
        quantity = llm._extract_quantity(answer)
        if quantity:
            data["quantity"] = quantity
            progress_made = True

    product_type = data.get("product_type")
    for item in missing:
        if item in params or item not in llm.REQUIRED_PARAMS.get(product_type, []):
            continue
        extracted_value = (llm._extract_params_from_text(answer, product_type) or {}).get(item)
        if extracted_value:
            params[item] = extracted_value
            progress_made = True

    return progress_made


def _looks_like_city_only_answer(answer: str, missing: list[str]) -> bool:
    if not answer or "delivery_city" not in missing:
        return False
    lowered = answer.casefold()
    if any(marker in lowered for marker in ("клиент", "заказчик", "объект", "жк", "дата", "поставка")):
        return False
    if any(ch.isdigit() for ch in answer):
        return False
    return len(answer.split()) <= 3


def _render_completed_caption(result: dict[str, Any]) -> str:
    lines = ["✅ Заявка принята. Прикладываю готовое КП."]

    row = result.get("row")
    if row:
        lines.append("✅ Данные внесены в CRM")

    yougile_task_id = result.get("yougile_task_id")
    if yougile_task_id:
        lines.append("✅ Задача поставлена менеджеру")

    return "\n".join(lines)


def _build_cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Да", callback_data="cancel_confirm_yes"),
                InlineKeyboardButton(text="Нет", callback_data="cancel_confirm_no"),
            ]
        ]
    )


def _build_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Отправить", callback_data="confirm_send")],
            [InlineKeyboardButton(text="Изменить заявку", callback_data="confirm_edit")],
            [InlineKeyboardButton(text="Отменить", callback_data="confirm_cancel")],
        ]
    )


def _make_notify(message: Message | None):
    async def _notify() -> None:
        if message is not None:
            await message.answer(CALCULATING_TEXT)

    return _notify


def _sanitize_filename_part(value: str) -> str:
    sanitized = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in value.strip())
    sanitized = " ".join(sanitized.split())
    return sanitized or "Без объекта"


def _build_offer_pdf_path(data: dict[str, Any], request_id: int) -> str:
    object_name = _sanitize_filename_part(str(data.get("object_name") or "Без объекта"))
    today = date.today().strftime("%d.%m.%Y")
    filename = f"Коммерческое предложение {object_name} {today}.pdf"
    return str(Path(config.DATA_DIR) / "temp" / filename)


async def _notify_admin(bot: Bot, text: str) -> None:
    try:
        await bot.send_message(config.ADMIN_TELEGRAM_ID, text)
    except Exception:
        logger.exception("Failed to notify admin")


def _build_excel_params(data: dict[str, Any]) -> dict[str, Any]:
    params = dict(data.get("params", {}))
    if _is_railing_flow(data):
        params.setdefault("высота_общая", BALCONY_DEFAULT_HEIGHT)
        params.setdefault("цвет", BALCONY_DEFAULT_COLOR)
        if data.get("quantity") is not None:
            params["количество"] = str(data["quantity"])
    return params


def _render_order_summary(data: dict[str, Any]) -> str:
    params = _build_excel_params(data)
    lines = []
    if data.get("routing_notice"):
        lines.extend([str(data["routing_notice"]), ""])
    lines.extend([
        "Проверьте данные перед расчётом:",
        "",
        f"Продукт: {data.get('product_type')}",
        f"Объект: {data.get('object_name')}",
        f"Клиент: {data.get('client_name')}",
        f"Телефон: {data.get('client_phone') or 'не указан'}",
        f"Количество: {data.get('quantity')}",
        f"Желаемая дата поставки: {data.get('delivery_date')}",
        f"Город поставки: {data.get('delivery_city')}",
    ])

    if data.get("drawing_path"):
        lines.append("Чертёж: прикреплён")

    if params:
        lines.append("")
        lines.append("Параметры:")
        for key, value in params.items():
            lines.append(f"- {_field_label(key)}: {value}")

    return "\n".join(lines)


def _render_balcony_defaults_summary(data: dict[str, Any]) -> str:
    params = dict(data.get("params", {}))
    height = params.get("высота_общая") or BALCONY_DEFAULT_HEIGHT
    color = params.get("цвет") or BALCONY_DEFAULT_COLOR
    return (
        "Проверьте данные для расчёта:\n\n"
        f"Объект: {data.get('object_name')}\n"
        f"Клиент: {data.get('client_name')}\n"
        f"Телефон: {data.get('client_phone') or 'не указан'}\n"
        f"Длина ограждения: {params.get('длина')}\n"
        f"Количество: {data.get('quantity')}\n"
        f"Желаемая дата поставки: {data.get('delivery_date')}\n"
        f"Город поставки: {data.get('delivery_city')}\n\n"
        "Значения по умолчанию:\n"
        f"- Высота общая: {height} мм\n"
        f"- Цвет: RAL {color}\n\n"
        "Оставить как есть или изменить?"
    )


async def _request_order_confirmation(state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    routed_product = _apply_balcony_length_routing(data)
    if routed_product != data.get("product_type"):
        await state.update_data(product_type=routed_product, routing_notice=BALCONY_ROUTING_NOTICE)
        data = await state.get_data()
    # Normalize balcony length to mm in params
    if data.get("product_type") in (llm.PRODUCT_BALCONIES, llm.PRODUCT_SMOKE_PASSAGES):
        params = dict(data.get("params", {}))
        raw_length = params.get("длина")
        if raw_length:
            length_mm = llm.normalize_length_to_mm(str(raw_length))
            if length_mm is not None:
                params["длина"] = str(length_mm)
                await state.update_data(params=params)
                data = await state.get_data()
    missing = _missing_for_confirmation(data)
    if missing:
        await state.update_data(missing=missing, state_updated_at=time.time())
        await state.set_state(IntakeForm.waiting_params)
        return {"status": "need_params", "missing": missing, "notice": data.get("routing_notice")}
    await state.set_state(IntakeForm.waiting_confirm)
    return {"status": "confirm_order", "summary": _render_order_summary(data)}


async def start_intake_flow(
    user_id: int,
    text: str,
    state: FSMContext,
    drawing_path: str | None = None,
    notify=None,
) -> dict[str, Any]:
    request_id = await db.create_request(user_id=user_id)
    try:
        extracted = await llm.extract_params(text, product_type=None)
    except Exception:
        logger.exception("LLM extraction failed for request_id=%s user_id=%s", request_id, user_id)
        await db.log_failure(user_id, request_id, "llm")
        await db.update_request(request_id, "error", error_type="llm")
        return {
            "status": "error",
            "error_type": "llm",
            "request_id": request_id,
            "retry_action": RETRY_BUTTON_TEXT,
        }

    if extracted["product_type"] is None:
        await db.update_request(request_id, "completed", product_type=None)
        return {"status": "nonstandard", "request_id": request_id, "source_text": text}

    missing = list(extracted["missing"])
    for required_field in ("object_name", "quantity", "client_name", "delivery_date", "delivery_city"):
        if not extracted.get(required_field):
            missing.append(required_field)
    missing = list(dict.fromkeys(missing))

    await state.update_data(
        request_id=request_id,
        product_type=extracted["product_type"],
        params=extracted["params"],
        missing=missing,
        client_name=extracted.get("client_name"),
        client_phone=extracted.get("client_phone"),
        object_name=extracted.get("object_name"),
        quantity=extracted.get("quantity"),
        delivery_date=extracted.get("delivery_date"),
        delivery_city=extracted.get("delivery_city"),
        retry_counts={},
        drawing_path=drawing_path,
        defaults_confirmed=False,
        state_updated_at=time.time(),
    )

    if missing:
        await state.set_state(IntakeForm.waiting_params)
        return {"status": "need_params", "missing": missing}

    return await _request_order_confirmation(state)


async def continue_after_params(user_id: int, state: FSMContext, notify=None) -> dict[str, Any]:
    data = await state.get_data()
    contact_name = data.get("client_name") or "Клиент"
    contact_phone = data.get("client_phone")
    object_name = data.get("object_name") or "Объект не указан"
    product_type = data["product_type"]
    params = _build_excel_params(data)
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

    if notify:
        await notify()

    pdf_path = _build_offer_pdf_path(data, request_id)
    step_result = await _run_step(
        user_id,
        request_id,
        "excel",
        excel.fill_and_export,
        product_type,
        params,
        drawing_path,
        pdf_path,
        _build_order_meta(data),
    )
    if step_result is not None:
        return step_result

    row_result = await _run_step(
        user_id,
        request_id,
        "sheets",
        sheets.write_kp_date,
        object_name,
        contact_name,
        product_type,
        params,
        data.get("delivery_city"),
    )
    if isinstance(row_result, dict):
        return row_result
    row = int(row_result)
    await state.update_data(contact_row=row)

    step_result = await _run_step(
        user_id,
        request_id,
        "yougile",
        yougile.create_card,
        product_type,
        contact_name,
        object_name,
        params,
    )
    if isinstance(step_result, dict):
        return step_result
    yougile_task_id = str(step_result)

    step_result = await _run_step(
        user_id,
        request_id,
        "yougile",
        yougile.attach_offer_pdf,
        yougile_task_id,
        pdf_path,
    )
    if isinstance(step_result, dict):
        return step_result
    yougile_offer_url = str(step_result)

    if drawing_path:
        step_result = await _run_step(
            user_id,
            request_id,
            "yougile",
            yougile.attach_drawing,
            yougile_task_id,
            drawing_path,
        )
        if isinstance(step_result, dict):
            return step_result

    await db.update_request(request_id, "completed", product_type=product_type, contact_id=contact_id)
    await state.clear()
    logger.info(
        "Request %s completed: pdf=%s sheet_row=%s yougile_task_id=%s yougile_offer_url=%s",
        request_id,
        pdf_path,
        row,
        yougile_task_id,
        yougile_offer_url,
    )
    return {
        "status": "completed",
        "request_id": request_id,
        "pdf_path": pdf_path,
        "row": row,
        "object_name": object_name,
        "yougile_task_id": yougile_task_id,
        "yougile_offer_url": yougile_offer_url,
    }


async def _maybe_continue_after_collection(user_id: int, state: FSMContext, notify=None) -> dict[str, Any]:
    data = await state.get_data()
    if _is_balcony_flow(data) and not data.get("defaults_confirmed"):
        await state.set_state(IntakeForm.waiting_defaults_confirm)
        return {"status": "confirm_defaults", "summary": _render_balcony_defaults_summary(data)}
    return await continue_after_params(user_id, state, notify=notify)


async def answer_missing_param(state: FSMContext, answer: str) -> dict[str, Any]:
    data = await state.get_data()
    missing = list(data.get("missing", []))
    params = dict(data.get("params", {}))
    retry_counts = dict(data.get("retry_counts", {}))

    if not missing:
        return {"status": "ready"}

    if len(missing) > 1:
        extracted = llm._pre_extract_from_text(answer, data.get("product_type"))
        progress_made = False

        for key in ("object_name", "client_name", "client_phone", "quantity", "delivery_date", "delivery_city"):
            value = extracted.get(key)
            if value:
                data[key] = value
                progress_made = True

        extracted_params = dict(extracted.get("params", {}))
        if extracted_params:
            params.update(extracted_params)
            progress_made = True

        if _apply_contextual_missing_hints(answer, missing, data, params):
            progress_made = True

        unresolved: list[str] = []
        for item in missing:
            if item in ("object_name", "client_name", "client_phone", "quantity", "delivery_date", "delivery_city"):
                if not data.get(item):
                    unresolved.append(item)
            elif not params.get(item):
                unresolved.append(item)

        for item in missing:
            retry_counts[item] = retry_counts.get(item, 0) + 1

        await state.update_data(
            params=params,
            missing=unresolved,
            retry_counts=retry_counts,
            state_updated_at=time.time(),
            object_name=data.get("object_name"),
            client_name=data.get("client_name"),
            client_phone=data.get("client_phone"),
            quantity=data.get("quantity"),
            delivery_date=data.get("delivery_date"),
            delivery_city=data.get("delivery_city"),
        )

        if "delivery_date" not in unresolved and data.get("delivery_date") and parse_date_str(str(data["delivery_date"])) is None:
            unresolved.insert(0, "delivery_date")
            await state.update_data(missing=unresolved)
            return {"status": "invalid_date", "param_name": "delivery_date"}

        if not progress_made and unresolved:
            return {"status": "need_params", "missing": unresolved, "params": params, "batch_retry": True}
        return {"status": "ready" if not unresolved else "need_params", "missing": unresolved, "params": params}

    param_name = missing[0]
    retry_counts[param_name] = retry_counts.get(param_name, 0) + 1
    missing.pop(0)

    extra: dict[str, Any] = {}
    if param_name == "object_name":
        extra["object_name"] = answer
    elif param_name == "quantity":
        extra["quantity"] = answer
    elif param_name == "client_name":
        extra["client_name"] = answer
    elif param_name == "client_phone":
        extra["client_phone"] = answer
    elif param_name == "delivery_date":
        delivery_date = llm._extract_delivery_date(answer) or answer
        if parse_date_str(delivery_date) is None:
            return {"status": "invalid_date", "param_name": param_name}
        extra["delivery_date"] = delivery_date
    elif param_name == "delivery_city":
        extra["delivery_city"] = llm._extract_delivery_city(answer) or answer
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


def _drawing_target_path(user_id: int, suffix: str) -> str:
    safe_suffix = suffix if suffix.startswith(".") else f".{suffix}" if suffix else ".bin"
    return str(Path(config.DATA_DIR) / "temp" / f"drawing-{user_id}{safe_suffix.lower()}")


async def cancel_flow(state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    request_id = data.get("request_id")
    if request_id is None:
        return {"status": "no_active_request"}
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


async def _send_intake_response(message: Message, result: dict[str, Any]) -> None:
    status = result.get("status")
    if status == "unsupported_material":
        material = result.get("material", "")
        await message.answer(
            f"Материал «{material}» мы не производим.\n"
            "Работаем только с чёрным металлом и оцинкованным металлом.\n"
            "Уточните материал и отправьте заявку заново."
        )
    elif status == "nonstandard":
        await _notify_admin(
            message.bot,
            "Нестандартная заявка требует внимания.\n"
            f"Пользователь: {message.from_user.id}\n"
            f"request_id: {result.get('request_id')}\n"
            f"Текст: {result.get('source_text', '(не передан)')}",
        )
        await message.answer("Такой продукт не поддерживается. Администратор уведомлён.")
    elif status == "need_params":
        missing = result.get("missing", [])
        if missing:
            text = _render_missing_prompt(missing)
            if result.get("notice"):
                text = f"{result['notice']}\n\n{text}"
            await message.answer(text)
    elif status == "invalid_date":
        await message.answer("Неверный формат даты. Используйте ДД.ММ.ГГГГ.")
    elif status == "confirm_defaults":
        await message.answer(result["summary"], reply_markup=_build_defaults_keyboard())
    elif status == "confirm_order":
        await message.answer(result["summary"], reply_markup=_build_confirm_keyboard())
    elif status == "completed":
        pdf_path = result.get("pdf_path")
        if pdf_path and Path(pdf_path).exists():
            pdf_file = Path(pdf_path)
            await message.answer_document(
                BufferedInputFile(pdf_file.read_bytes(), filename=pdf_file.name),
                caption=_render_completed_caption(result),
            )
        else:
            await message.answer(_render_completed_caption(result))
    elif status == "error":
        await _notify_admin(
            message.bot,
            "Ошибка при обработке заявки.\n"
            f"Пользователь: {message.from_user.id}\n"
            f"request_id: {result.get('request_id')}\n"
            f"Этап: {result.get('error_type')}",
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text=RETRY_BUTTON_TEXT, callback_data="retry")]]
        )
        await message.answer(
            "Произошла ошибка при обработке заявки. Администратор уведомлён.",
            reply_markup=kb,
        )


@router.message(Command("cancel"))
async def on_cancel(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    if data.get("request_id") is None:
        await message.answer("Сейчас нет активной заявки для отмены.")
        return
    previous_state = await state.get_state()
    await state.update_data(cancel_return_state=previous_state)
    await state.set_state(IntakeForm.waiting_cancel_confirm)
    await message.answer("Отменить текущую заявку?", reply_markup=_build_cancel_keyboard())


@router.message(IntakeForm.waiting_params, F.text)
async def on_waiting_param(message: Message, state: FSMContext) -> None:
    await _handle_waiting_param_input(message, state, message.text or "")


async def _handle_waiting_param_input(message: Message, state: FSMContext, text: str) -> None:
    result = await answer_missing_param(state, text)
    if result["status"] == "invalid_date":
        await message.answer("Неверный формат даты. Используйте ДД.ММ.ГГГГ.")
        return
    if result["status"] == "need_params" and result.get("missing"):
        text = _render_missing_prompt(result["missing"])
        if result.get("notice"):
            text = f"{result['notice']}\n\n{text}"
        await message.answer(text)
        return

    confirmation = await _request_order_confirmation(state)
    await _send_intake_response(message, confirmation)


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_keep")
async def on_defaults_keep(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    params.setdefault("высота_общая", BALCONY_DEFAULT_HEIGHT)
    params.setdefault("цвет", BALCONY_DEFAULT_COLOR)
    await state.update_data(params=params, defaults_confirmed=True, state_updated_at=time.time())
    final = await continue_after_params(
        callback.from_user.id,
        state,
        notify=_make_notify(callback.message),
    )
    if callback.message:
        await _send_intake_response(callback.message, final)
    await callback.answer("Принято")


@router.callback_query(IntakeForm.waiting_confirm, F.data == "confirm_send")
async def on_confirm_send(callback: CallbackQuery, state: FSMContext) -> None:
    final = await _maybe_continue_after_collection(
        callback.from_user.id,
        state,
        notify=_make_notify(callback.message),
    )
    if callback.message:
        await _send_intake_response(callback.message, final)
    await callback.answer("Запускаю расчёт")


@router.callback_query(IntakeForm.waiting_confirm, F.data == "confirm_edit")
async def on_confirm_edit(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message:
        await callback.message.answer("Хорошо. Отправьте заявку заново одним сообщением или голосом.")
    await callback.answer("Заявка сброшена")


@router.callback_query(IntakeForm.waiting_confirm, F.data == "confirm_cancel")
async def on_confirm_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    previous_state = await state.get_state()
    await state.update_data(cancel_return_state=previous_state)
    await state.set_state(IntakeForm.waiting_cancel_confirm)
    if callback.message:
        await callback.message.answer("Отменить текущую заявку?", reply_markup=_build_cancel_keyboard())
    await callback.answer()


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_noop")
async def on_defaults_noop(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_change_height")
async def on_defaults_change_height(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(default_change_queue=[], state_updated_at=time.time())
    await state.set_state(IntakeForm.waiting_default_height)
    if callback.message:
        await callback.message.answer("Укажите высоту общую в мм. Меньше 1200 мм ставить нельзя.")
    await callback.answer()


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_change_color")
async def on_defaults_change_color(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(default_change_queue=[], state_updated_at=time.time())
    await state.set_state(IntakeForm.waiting_default_color)
    if callback.message:
        await callback.message.answer("Укажите цвет, например 9005 или RAL 7024.")
    await callback.answer()


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_change_both")
async def on_defaults_change_both(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(default_change_queue=["color"], state_updated_at=time.time())
    await state.set_state(IntakeForm.waiting_default_height)
    if callback.message:
        await callback.message.answer("Укажите высоту общую в мм. Меньше 1200 мм ставить нельзя.")
    await callback.answer()


@router.message(IntakeForm.waiting_default_height, F.text)
async def on_default_height(message: Message, state: FSMContext) -> None:
    raw_value = (message.text or "").strip()
    digits = "".join(ch for ch in raw_value if ch.isdigit())
    if not digits:
        await message.answer("Укажите высоту числом в мм.")
        return
    if int(digits) < 1200:
        await message.answer("Высота не может быть меньше 1200 мм по ГОСТ. Укажите 1200 мм или больше.")
        return

    data = await state.get_data()
    params = dict(data.get("params", {}))
    params["высота_общая"] = digits
    queue = list(data.get("default_change_queue", []))
    await state.update_data(params=params, default_change_queue=queue, state_updated_at=time.time())

    if queue:
        next_field = queue.pop(0)
        await state.update_data(default_change_queue=queue)
        if next_field == "color":
            await state.set_state(IntakeForm.waiting_default_color)
            await message.answer("Укажите цвет, например 9005 или RAL 7024.")
            return

    await state.update_data(defaults_confirmed=True)
    final = await continue_after_params(
        message.from_user.id,
        state,
        notify=_make_notify(message),
    )
    await _send_intake_response(message, final)


@router.message(IntakeForm.waiting_default_color, F.text)
async def on_default_color(message: Message, state: FSMContext) -> None:
    color_value = _normalize_color_value(message.text or "")
    params = dict((await state.get_data()).get("params", {}))
    params["цвет"] = color_value
    await state.update_data(params=params, defaults_confirmed=True, state_updated_at=time.time())
    final = await continue_after_params(
        message.from_user.id,
        state,
        notify=_make_notify(message),
    )
    await _send_intake_response(message, final)


@router.message(IntakeForm.waiting_drawing, F.text)
async def on_drawing_description(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    drawing_path = data.get("drawing_path")
    await state.clear()
    result = await start_intake_flow(
        message.from_user.id,
        message.text or "",
        state,
        drawing_path=drawing_path,
        notify=_make_notify(message),
    )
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
    if len(text) < STT_MIN_LENGTH:
        await message.answer(STT_TOO_SHORT_TEXT)
        return
    await message.answer(LLM_PROCESSING_TEXT)
    result = await start_intake_flow(
        message.from_user.id,
        text,
        state,
        notify=_make_notify(message),
    )
    await _send_intake_response(message, result)


@router.message(IntakeForm.waiting_params, F.voice)
async def on_waiting_param_voice(message: Message, bot: Bot, state: FSMContext) -> None:
    file_info = await bot.get_file(message.voice.file_id)
    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
        tmp_path = tmp.name
    await bot.download_file(file_info.file_path, destination=tmp_path)
    try:
        text = await stt.transcribe(tmp_path)
    finally:
        os.unlink(tmp_path)
    if len(text) < STT_MIN_LENGTH:
        await message.answer(STT_TOO_SHORT_TEXT)
        return
    await _handle_waiting_param_input(message, state, text)


@router.callback_query(F.data == "retry")
async def on_retry(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if not data.get("request_id") or not data.get("product_type"):
        await callback.answer("Нет активной заявки для повтора.", show_alert=True)
        return

    if callback.message:
        result = await continue_after_params(callback.from_user.id, state)
        await _send_intake_response(callback.message, result)
    await callback.answer("Повторяю шаги")


@router.message(F.photo, StateFilter(None))
async def on_photo(message: Message, bot: Bot, state: FSMContext) -> None:
    photo = message.photo[-1]
    file_info = await bot.get_file(photo.file_id)
    tmp_path = _drawing_target_path(message.from_user.id, ".jpg")
    await bot.download_file(file_info.file_path, destination=tmp_path)
    await handle_drawing_without_text(state, tmp_path)
    await message.answer("Чертёж сохранён. Опишите заявку текстом.")


@router.message(F.document, StateFilter(None))
async def on_document(message: Message, bot: Bot, state: FSMContext) -> None:
    document: Document = message.document
    suffix = Path(document.file_name or "").suffix.lower()
    supported = {".pdf", ".png", ".jpg", ".jpeg"}
    if suffix not in supported:
        await message.answer("Поддерживаются чертежи в JPG, PNG или PDF.")
        return

    file_info = await bot.get_file(document.file_id)
    tmp_path = _drawing_target_path(message.from_user.id, suffix)
    await bot.download_file(file_info.file_path, destination=tmp_path)
    await handle_drawing_without_text(state, tmp_path)
    await message.answer("Чертёж сохранён. Опишите заявку текстом.")


@router.message(F.text & ~F.text.startswith("/"), StateFilter(None))
async def on_text(message: Message, state: FSMContext) -> None:
    await message.answer(LLM_PROCESSING_TEXT)
    result = await start_intake_flow(
        message.from_user.id,
        message.text or "",
        state,
        notify=_make_notify(message),
    )
    await _send_intake_response(message, result)


@router.callback_query(IntakeForm.waiting_cancel_confirm, F.data == "cancel_confirm_yes")
async def on_cancel_confirm_yes(callback: CallbackQuery, state: FSMContext) -> None:
    await cancel_flow(state)
    if callback.message:
        await callback.message.answer("Заявка отменена.")
    await callback.answer("Отменено")


@router.callback_query(IntakeForm.waiting_cancel_confirm, F.data == "cancel_confirm_no")
async def on_cancel_confirm_no(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    previous_state = data.get("cancel_return_state")
    await state.update_data(cancel_return_state=None)
    if previous_state:
        await state.set_state(previous_state)
    elif data.get("missing"):
        await state.set_state(IntakeForm.waiting_params)
    else:
        await state.clear()
    if callback.message:
        await callback.message.answer("Продолжаем работу по заявке.")
    await callback.answer("Продолжаем")
