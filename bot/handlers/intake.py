from __future__ import annotations

import logging
import math
import os
import re
import tempfile
import time
import asyncio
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
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from bot import db
from bot.config import config
from bot.locks import intake_start_lock, stt_llm_queue
from bot.products import intake_rules, registry
from bot.services import contacts, drawing_selector, excel, llm, sheets, stt, yougile
from bot.skill_sets import RUNTIME_ACCEPTANCE_SKILLS
from bot.services.reporting import parse_date_str
from bot.states import IntakeForm
from bot.structured_logs import elapsed_ms, log_event

logger = logging.getLogger(__name__)

router = Router()

RETRY_BUTTON_TEXT = "Повторить незавершённые шаги"
CANCEL_PROCESSING_TEXT = "Отменить заявку"
DEFAULTS_SEPARATOR_TEXT = "Изменить значения"
CALCULATING_TEXT = "Рассчитываю, подождите..."
STT_TOO_SHORT_TEXT = "Не расслышал, повторите или напишите текстом."
STT_MIN_LENGTH = 10
TEXT_INTAKE_COLLECT_SECONDS = 8.0
LLM_TIMEOUT_MINUTES = max(1, math.ceil(llm.OLLAMA_TIMEOUT / 60))
LLM_PROCESSING_TEXT = (
    f"⏳ Обрабатываю Ваш запрос. На размышление потрачу до {LLM_TIMEOUT_MINUTES} мин."
)
PARAM_QUESTION: dict[str, str] = {
    "object_name": "Для какого объекта расчёт? Укажите название ЖК или объекта.",
    "quantity": "Укажите количество изделий.",
    "client_name": "Укажите имя клиента или название компании.",
    "client_phone": "Укажите телефон клиента.",
    "delivery_date": "Укажите желаемую дату поставки на объект в формате ДД.ММ.ГГГГ.",
    "delivery_city": "Укажите город поставки.",
    "длина": "Укажите длину ограждения в мм.",
    "рабочая_длина_профиля": "Укажите рабочую длину профиля в мм.",
    "тип_бордюра": "Выберите тип бордюра.",
    "толщина_профиля": "Выберите толщину профиля до сгиба в мм. Доступно: 1,2; 1; 0,75; 0,65.",
    "толщина_фасада": "Укажите толщину фасада в мм (утеплитель + вент зазор).",
    "толщина_кассеты": "Толщина кассеты: оставить металл 0,8 мм или указать другую толщину?",
    "размеры_короба": "Подтвердите порядок размеров ширина × высота × глубина или напишите размеры с подписями: ширина, высота, глубина.",
}

BALCONY_DEFAULT_HEIGHT = "1250"
BALCONY_DEFAULT_COLOR = "9005"
AC_BOX_DEFAULT_VARIANT_NOTICE = (
    "Тип короба не указан — поставил по умолчанию: <b>С удлинителем</b>. "
    "Если нужен вариант без удлинителя, нажмите «Без удлинителя»."
)


def _question_for(param_name: str) -> str:
    return PARAM_QUESTION.get(param_name, f"Укажите: {param_name}")


def should_confirm(field: llm.ExtractedField, field_name: str, product_config: Any) -> bool:
    if field.reason in {"ambiguous", "conflict"}:
        return True
    if not field.validated:
        return True
    if field.source in {"regex", "user"}:
        return False
    if field.source == "default":
        return False
    critical_fields = getattr(product_config, "critical_fields", frozenset())
    return field.source == "llm" and field_name in critical_fields


_NAVIGATION_INTENTS = frozenset([
    "новая заявка", "новый расчёт", "новый расчет", "расчёт", "расчет",
    "заявка", "привет", "начать", "старт", "start", "привет",
])


def _is_navigation_intent(text: str) -> bool:
    return text.strip().casefold() in _NAVIGATION_INTENTS


def _llm_processing_text() -> str:
    status = stt_llm_queue.status_for_next_job()
    if status.state == "queued":
        return (
            "⏳ Обрабатываю предыдущий запрос, вы следующий "
            f"(~{status.estimate_minutes} мин)."
        )
    return LLM_PROCESSING_TEXT


def _build_processing_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=CANCEL_PROCESSING_TEXT, callback_data="cancel_processing")]]
    )


def _build_intake_collecting_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Готово ✓", callback_data="intake_ready")]]
    )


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
        "рабочая_длина_профиля": "Рабочая длина профиля",
        "тип_бордюра": "Тип бордюра",
        "толщина_профиля": "Толщина профиля",
        "длина_монтажной_части": "Длина монтажной части",
        "место_под_покрытие": "Место под покрытие",
        "тип_покрытия": "Тип покрытия",
        "количество": "Количество",
    }
    labels.update(
        {
            "ширина": "Ширина",
            "высота": "Высота",
        "глубина": "Глубина",
        "цвет": "Цвет",
        "тип_короба": "Тип короба",
        "толщина_фасада": "Толщина фасада",
        "толщина_кассеты": "Толщина кассеты",
        "размеры_короба": "Размеры короба",
        }
    )
    return labels.get(param_name, param_name)


_FIELD_EMOJI: dict[str, str] = {
    "object_name": "🏗️",
    "client_name": "👤",
    "client_phone": "📞",
    "delivery_date": "📅",
    "delivery_city": "🚚",
    "quantity": "🔢",
    "ширина": "↔️",
    "высота": "↕️",
    "глубина": "↗️",
    "цвет": "🫟",
    "тип_короба": "🔹",
    "толщина_кассеты": "🔸",
    "толщина_фасада": "📐",
    "размеры_короба": "📏",
    "длина": "📏",
    "рабочая_длина_профиля": "📏",
    "тип_бордюра": "🔹",
    "толщина_профиля": "📐",
}

def _render_missing_prompt(missing: list[str]) -> str:
    unique_missing = list(dict.fromkeys(missing))
    if len(unique_missing) == 1:
        return _question_for(unique_missing[0])

    lines = ["Уточните пожалуйста несколько данных для расчёта:"]
    for item in unique_missing:
        emoji = _FIELD_EMOJI.get(item, "•")
        lines.append(f"{emoji} {_field_label(item)}")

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
        elif item == "рабочая_длина_профиля":
            example_parts.append("Рабочая длина профиля: 1200")
        elif item == "тип_бордюра":
            example_parts.append("Тип бордюра: L-бордюр")
        elif item == "толщина_профиля":
            example_parts.append("Толщина профиля: 1,2")
        elif item == "размеры_короба":
            example_parts.append("Ширина: 570")
            example_parts.append("Высота: 630")
            example_parts.append("Глубина: 900")
        elif item == "толщина_кассеты":
            example_parts.append("Толщина кассеты (толщина стенок корзины короба кондиционера): 0,8")
        elif item == "толщина_фасада":
            example_parts.append("Толщина фасада (утеплитель + вент зазор): 300")

    if example_parts:
        lines.append("")
        lines.append("Можете ответить одним сообщением или голосом, например:")
        lines.extend(example_parts)
    return "\n".join(lines)


def _requires_defaults_confirmation(data: dict[str, Any]) -> bool:
    return bool(_product_config_for_data(data).defaults_confirmation_fields)


def _quantity_param_for_data(data: dict[str, Any]) -> str | None:
    return _product_config_for_data(data).quantity_param


def _apply_length_routing(data: dict[str, Any]) -> str:
    product_config = _product_config_for_data(data)
    product_type = product_config.display_name
    rule = product_config.length_routing
    if rule is None:
        return product_type
    length_raw = data.get("params", {}).get(rule.param_name)
    if not length_raw:
        return product_type
    length_mm = llm.normalize_length_to_mm(str(length_raw))
    if length_mm is None:
        return product_type
    if length_mm > rule.threshold_mm:
        return registry.get_product(rule.target_product_id).display_name
    return product_type


def _build_length_routing_notice(source_product: str, routed_product: str) -> str:
    source_config = registry.get_product(source_product)
    rule = source_config.length_routing
    threshold_mm = rule.threshold_mm if rule else 4000
    return (
        f"ℹ️ Длина больше {threshold_mm} мм, поэтому я заменил продукт на "
        f"«{routed_product}» и использую соответствующий расчёт."
    )


def _missing_for_confirmation(data: dict[str, Any]) -> list[str]:
    product_missing = intake_rules.missing_for_confirmation(data)
    if product_missing is not None:
        return product_missing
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
        "quantity": data.get("quantity"),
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


def _ac_box_dimensions_are_filled(params: dict[str, Any]) -> bool:
    return all(params.get(name) for name in ("ширина", "высота", "глубина"))


_BARE_DIMENSION_TRIPLET_RE = re.compile(
    r"^\s*\d{1,5}(?:[\s,;xх*×]+\d{1,5}){2}\s*$",
    re.IGNORECASE,
)


def _extract_bare_dimension_triplet(answer: str) -> list[str] | None:
    if _BARE_DIMENSION_TRIPLET_RE.match(answer):
        return re.findall(r"\d+", answer)
    for line in answer.splitlines():
        if _BARE_DIMENSION_TRIPLET_RE.match(line):
            return re.findall(r"\d+", line)
    return None


def _apply_ordered_ac_box_dimensions_answer(answer: str, missing: list[str], params: dict[str, Any]) -> bool:
    needs_order_confirm = "размеры_короба" in missing
    needs_dimension_fields = all(name in missing for name in ("ширина", "высота", "глубина"))
    if not needs_order_confirm and not needs_dimension_fields:
        return False
    if _ac_box_dimensions_are_filled(params) and not params.get("_dimensions_order_unconfirmed"):
        return False
    values = re.findall(r"\d+", answer)
    if needs_order_confirm:
        if len(values) < 3:
            return False
    else:
        # Fresh request: only a message that is exactly three plain numbers
        # (or a separate line with them) is read as width/height/depth.
        values = _extract_bare_dimension_triplet(answer) or []
        if not values:
            return False
    params["ширина"] = values[0]
    params["высота"] = values[1]
    params["глубина"] = values[2]
    params.pop("_dimensions_order_unconfirmed", None)
    return True


def _is_yes_answer(answer: str) -> bool:
    return answer.strip().casefold() in {"да", "ок", "окей", "верно", "подтверждаю", "правильно"}


def _looks_like_city_only_answer(answer: str, missing: list[str]) -> bool:
    if not answer or "delivery_city" not in missing:
        return False
    lowered = answer.casefold()
    if _looks_like_company_answer(answer):
        return False
    if any(marker in lowered for marker in ("клиент", "заказчик", "объект", "жк", "дата", "поставка")):
        return False
    if any(ch.isdigit() for ch in answer):
        return False
    return len(answer.split()) <= 3


def _looks_like_company_answer(answer: str) -> bool:
    lowered = answer.strip().casefold()
    return bool(re.match(r"^(?:ооо|ип|ао|пао|зао|оао)\b", lowered))


def _render_completed_caption(result: dict[str, Any]) -> str:
    lines = ["✅ Заявка принята. Прикладываю готовое КП."]

    row = result.get("row")
    if row:
        lines.append(f"✅ Данные внесены в Google Таблицы, строка {row}")

    if result.get("yougile_task_id"):
        lines.append("✅ Задача поставлена в YouGile.")

    warnings = result.get("warnings") or []
    if warnings:
        lines.append("⚠️ Предупреждения: " + "; ".join(str(item) for item in warnings))

    return "\n".join(lines)


def _render_artifact_acceptance_report(result: dict[str, Any]) -> str:
    lines = []
    acceptance_result = result.get("acceptance_result")
    if acceptance_result:
        lines.append(f"Acceptance result: {acceptance_result}")

    selected_skills = result.get("selected_skills") or []
    if selected_skills:
        lines.append("Selected skills: " + ", ".join(str(item) for item in selected_skills))

    blockers = result.get("blockers") or []
    if blockers:
        lines.append("Blockers:")
        lines.extend(f"- {item}" for item in blockers)

    warnings = result.get("warnings") or []
    if warnings:
        lines.append("Warnings:")
        lines.extend(f"- {item}" for item in warnings)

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


def _build_confirm_keyboard(
    options: list[intake_rules.FieldOptions] | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for option in options or []:
        for choice in option.choices:
            rows.append([InlineKeyboardButton(text=choice.label, callback_data=choice.callback_data)])
    rows.extend(
        [
            [InlineKeyboardButton(text="Отправить", callback_data="confirm_send")],
            [InlineKeyboardButton(text="Изменить заявку", callback_data="confirm_edit")],
            [InlineKeyboardButton(text="Отменить", callback_data="confirm_cancel")],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _build_field_option_keyboard(
    options: intake_rules.FieldOptions | list[intake_rules.FieldOptions] | None,
    *,
    edit: bool,
    include_without_extension_switch: bool = False,
) -> InlineKeyboardMarkup:
    if options is None:
        option_list: list[intake_rules.FieldOptions] = []
    elif isinstance(options, intake_rules.FieldOptions):
        option_list = [options]
    else:
        option_list = list(options)
    if not option_list and not include_without_extension_switch:
        return InlineKeyboardMarkup(inline_keyboard=[])
    rows = []
    for option in option_list:
        for choice in option.choices:
            callback_data = choice.edit_callback_data if edit else choice.callback_data
            rows.append([InlineKeyboardButton(text=choice.label, callback_data=callback_data)])
    if include_without_extension_switch:
        rows.append([InlineKeyboardButton(text="Без удлинителя", callback_data="ac_box_variant_without_extension")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _field_options_for_response(
    result: dict[str, Any],
    data: dict[str, Any] | None = None,
) -> list[intake_rules.FieldOptions]:
    missing = list(result.get("missing") or [])
    options = intake_rules.options_for_missing(missing)
    by_field = {option.field_name: option for option in options}
    for field_name in result.get("force_option_fields") or []:
        option = intake_rules.option_for_field(str(field_name))
        if option is not None:
            by_field.setdefault(option.field_name, option)
    if data:
        for option in intake_rules.always_options_for_data(data):
            by_field.setdefault(option.field_name, option)
    return list(by_field.values())


def _build_drawing_decision_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Да", callback_data="drawing_yes"),
                InlineKeyboardButton(text="Нет", callback_data="drawing_no"),
            ]
        ]
    )


def _build_product_choice_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=product.display_name, callback_data=f"select_product:{product.product_id}")]
            for product in registry.PRODUCTS
        ]
    )


def _resolve_product_choice_text(text: str) -> registry.ProductConfig | None:
    normalized_text = " ".join(text.casefold().split())
    if not normalized_text:
        return None
    matches: list[tuple[int, registry.ProductConfig]] = []
    for product in registry.PRODUCTS:
        candidates = (
            product.product_id,
            product.display_name,
            *product.aliases,
            *product.historical_names,
        )
        for candidate in candidates:
            normalized_candidate = " ".join(str(candidate).casefold().split())
            if not normalized_candidate:
                continue
            if normalized_text == normalized_candidate or normalized_candidate in normalized_text:
                matches.append((len(normalized_candidate), product))
    if not matches:
        return None
    return max(matches, key=lambda item: item[0])[1]


def _build_resume_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Продолжить", callback_data="resume_continue")],
            [InlineKeyboardButton(text="Новая заявка", callback_data="resume_new")],
        ]
    )


def _editable_fields_for_data(data: dict[str, Any]) -> list[str]:
    fields = ["object_name", "client_name", "client_phone", "quantity", "delivery_date", "delivery_city"]
    params = data.get("params") or {}
    product_config = _product_config_for_data(data)
    for field_name in product_config.required_params:
        if field_name not in fields:
            fields.append(field_name)
    for field_name in product_config.defaults_confirmation_fields:
        if field_name not in fields:
            fields.append(field_name)
    for field_name in params:
        if field_name not in fields and field_name != "positions":
            fields.append(field_name)
    return fields


def _build_edit_keyboard(data: dict[str, Any]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for field_name in _editable_fields_for_data(data):
        rows.append([InlineKeyboardButton(text=_field_label(field_name), callback_data=f"edit_field:{field_name}")])
    rows.append([InlineKeyboardButton(text="Назад к проверке", callback_data="edit_back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _render_edit_menu(data: dict[str, Any]) -> str:
    lines = ["Что изменить?", ""]
    for field_name in _editable_fields_for_data(data):
        lines.append(f"- {_field_label(field_name)}: {_editable_field_value(data, field_name)}")
    lines.extend(["", "Выберите поле кнопкой. Новое значение можно отправить текстом или голосом."])
    return "\n".join(lines)


def _editable_field_value(data: dict[str, Any], field_name: str) -> Any:
    if field_name in ("object_name", "client_name", "client_phone", "quantity", "delivery_date", "delivery_city"):
        return data.get(field_name) or "не указано"
    params = data.get("params") or {}
    product_config = _product_config_for_data(data)
    value = params.get(field_name)
    if value in (None, "") and field_name in product_config.defaults:
        value = product_config.defaults[field_name]
    return _display_field_value(field_name, value)


def _display_field_value(field_name: str, value: Any) -> str:
    if value in (None, ""):
        return "не указано"
    option_label = intake_rules.option_label_for_value(field_name, str(value))
    if option_label:
        return option_label
    if field_name == "тип_короба" and value:
        return intake_rules.variant_label(str(value))
    if field_name == "тип_бордюра" and value:
        return "T-бордюр" if value == "t_bordure" else "L-бордюр"
    if field_name == "толщина_кассеты" and value:
        return f"металл {value} мм"
    if field_name == "цвет" and value:
        return f"RAL {value}"
    if field_name == "высота_общая" and value:
        return f"{value} мм"
    if field_name in {"высота", "длина", "рабочая_длина_профиля", "длина_монтажной_части", "место_под_покрытие", "толщина_профиля"} and value:
        return f"{value} мм"
    return str(value)


def _selection_ack(field_name: str, value: Any) -> str:
    return f"Выбрано: {_field_label(field_name)} — {_display_field_value(field_name, value)}"


def _callback_selection_ack(callback_data: str, field_name: str, value: Any) -> str:
    label = intake_rules.option_label_from_callback(callback_data)
    if label:
        return f"Выбрано: {_field_label(field_name)} — {label}"
    return _selection_ack(field_name, value)


def _make_notify(message: Message | None):
    async def _notify() -> None:
        if message is not None:
            await message.answer(CALCULATING_TEXT, reply_markup=_build_processing_keyboard())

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
    product_params = intake_rules.build_excel_params(data)
    if product_params is not None:
        return product_params
    params = dict(data.get("params", {}))
    product_config = _product_config_for_data(data)
    for key, value in product_config.defaults.items():
        params.setdefault(key, value)
    quantity_param = _quantity_param_for_data(data)
    if quantity_param and data.get("quantity") is not None:
        params[quantity_param] = str(data["quantity"])
    return params


def _render_order_summary(data: dict[str, Any]) -> str:
    product_summary = intake_rules.render_order_summary(data)
    if product_summary is not None:
        return product_summary
    params = _build_excel_params(data)
    llm_critical: set[str] = set(data.get("llm_critical_fields") or [])

    def _fmt(field_name: str, value: Any, fallback: str = "не указан") -> str:
        v = value if value is not None else fallback
        return f"{v} (авт.)" if field_name in llm_critical else str(v)

    lines = []
    if data.get("routing_notice"):
        lines.extend([str(data["routing_notice"]), ""])
    lines.extend([
        "Проверьте данные перед расчётом:",
        "",
        f"Продукт: {data.get('product_type')}",
        f"Объект: {data.get('object_name')}",
        f"Клиент: {_fmt('client_name', data.get('client_name'))}",
        f"Телефон: {data.get('client_phone') or 'не указан'}",
        f"Количество: {data.get('quantity')}",
        f"Желаемая дата поставки: {_fmt('delivery_date', data.get('delivery_date'))}",
        f"Город поставки: {data.get('delivery_city')}",
    ])

    if data.get("drawing_path"):
        lines.append("Чертёж: прикреплён")

    if params:
        lines.append("")
        lines.append("Параметры:")
        for key, value in params.items():
            lines.append(f"- {_field_label(key)}: {_display_field_value(key, value)}")

    return "\n".join(lines)


def _render_defaults_summary(data: dict[str, Any]) -> str:
    params = dict(data.get("params", {}))
    product_config = _product_config_for_data(data)
    lines = [
        "Проверьте данные для расчёта:",
        "",
        f"Объект: {data.get('object_name')}",
        f"Клиент: {data.get('client_name')}",
        f"Телефон: {data.get('client_phone') or 'не указан'}",
    ]
    if "длина" in product_config.required_params:
        lines.append(f"Длина ограждения: {params.get('длина')}")
    else:
        for field_name in product_config.required_params:
            lines.append(f"{_field_label(field_name)}: {params.get(field_name)}")
    lines.extend([
        f"Количество: {data.get('quantity')}",
        f"Желаемая дата поставки: {data.get('delivery_date')}",
        f"Город поставки: {data.get('delivery_city')}",
    ])
    lines.extend(["", "Значения по умолчанию:"])
    for field_name in product_config.defaults_confirmation_fields:
        value = params.get(field_name) or product_config.defaults[field_name]
        suffix = " мм" if field_name == "высота_общая" else ""
        prefix = "RAL " if field_name == "цвет" else ""
        lines.append(f"- {_field_label(field_name)}: {prefix}{value}{suffix}")
    lines.extend(["", "Оставить как есть или изменить?"])
    return "\n".join(lines)


async def _request_order_confirmation(state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    routed_product = _apply_length_routing(data)
    if routed_product != data.get("product_type"):
        await state.update_data(
            product_type=routed_product,
            routing_notice=_build_length_routing_notice(data["product_type"], routed_product),
        )
        data = await state.get_data()
    normalize_length_param = _product_config_for_data(data).normalize_length_param
    if normalize_length_param:
        params = dict(data.get("params", {}))
        raw_length = params.get(normalize_length_param)
        if raw_length:
            length_mm = llm.normalize_length_to_mm(str(raw_length))
            if length_mm is not None:
                params[normalize_length_param] = str(length_mm)
                await state.update_data(params=params)
                data = await state.get_data()
    defaulted_variant = await _ensure_ac_box_default_variant(state, data)
    if defaulted_variant:
        data = await state.get_data()
    if intake_rules.confirmation_blocker(data) == intake_rules.TOO_MANY_AC_BOX_POSITIONS:
        await state.update_data(state_updated_at=time.time())
        await state.set_state(IntakeForm.waiting_params)
        return {"status": "too_many_ac_box_positions"}
    missing = _missing_for_confirmation(data)
    if missing:
        await state.update_data(missing=missing, state_updated_at=time.time())
        await state.set_state(IntakeForm.waiting_params)
        notice = data.get("routing_notice")
        if defaulted_variant:
            notice = "\n\n".join(part for part in (notice, AC_BOX_DEFAULT_VARIANT_NOTICE) if part)
        result: dict[str, Any] = {"status": "need_params", "missing": missing, "notice": notice}
        if intake_rules.ac_box_variant_switch_allowed(data):
            result["allow_without_extension_switch"] = True
        illustration = None
        if not data.get("missing_illustration_sent"):
            illustration = intake_rules.illustration_for_missing(data.get("product_type"), missing)
        if illustration is not None:
            result["illustration_path"] = str(illustration)
            await state.update_data(missing_illustration_sent=True)
        return _add_always_clickable_options(result, data)
    await state.set_state(IntakeForm.waiting_confirm)
    result = {"status": "confirm_order", "summary": _render_order_summary(data)}
    if defaulted_variant:
        result["notice"] = AC_BOX_DEFAULT_VARIANT_NOTICE
    illustration = None if data.get("missing_illustration_sent") else _confirmation_illustration_for(data)
    if illustration is not None:
        result["illustration_path"] = str(illustration)
        await state.update_data(missing_illustration_sent=True)
    return _add_always_clickable_options(result, data)


async def _ensure_ac_box_default_variant(state: FSMContext, data: dict[str, Any]) -> bool:
    if data.get("product_type") != registry.PRODUCT_AC_BOXES:
        return False
    params = dict(data.get("params") or {})
    if params.get("тип_короба") or params.get("тип"):
        return False
    params["тип_короба"] = "with_extension"
    await state.update_data(
        params=params,
        ac_box_variant_defaulted=True,
        state_updated_at=time.time(),
    )
    return True


def _confirmation_illustration_for(data: dict[str, Any]) -> Path | None:
    if data.get("product_type") != registry.PRODUCT_AC_BOXES:
        return None
    illustration = intake_rules.AC_BOX_ILLUSTRATION
    return illustration if illustration.exists() else None


def _product_config_for_data(data: dict[str, Any]) -> registry.ProductConfig:
    product_type = data.get("product_type")
    if isinstance(product_type, str):
        try:
            return registry.get_product(product_type)
        except KeyError:
            pass
    return registry.get_default_product()


def _add_always_clickable_options(result: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    if data.get("product_type") != registry.PRODUCT_FLEXIBLE_BORDERS:
        return result
    updated = dict(result)
    updated["force_option_fields"] = ["тип_бордюра", "толщина_профиля"]
    return updated


async def start_intake_flow(
    user_id: int,
    text: str,
    state: FSMContext,
    drawing_path: str | None = None,
    notify=None,
    dry_run: bool = False,
) -> dict[str, Any]:
    request_id = await db.create_request(user_id=user_id)
    llm_started_at = time.perf_counter()
    try:
        extracted = await llm.extract_params(text, product_type=None)
    except Exception:
        duration_ms = elapsed_ms(llm_started_at, time.perf_counter())
        log_event(
            request_id=request_id,
            manager_id=user_id,
            stage="llm",
            result="failed",
            duration_ms=duration_ms,
            error_type="llm",
        )
        logger.exception("LLM extraction failed for request_id=%s user_id=%s", request_id, user_id)
        await db.log_failure(user_id, request_id, "llm")
        await db.update_request(request_id, "error", error_type="llm")
        return {
            "status": "error",
            "error_type": "llm",
            "request_id": request_id,
            "retry_action": RETRY_BUTTON_TEXT,
        }
    duration_ms = elapsed_ms(llm_started_at, time.perf_counter())
    log_event(
        request_id=request_id,
        manager_id=user_id,
        product_id=extracted.get("product_type"),
        stage="llm",
        result="success",
        duration_ms=duration_ms,
        fields_found=_fields_found(extracted),
        fields_missing=list(extracted.get("missing") or []),
    )

    if extracted["product_type"] is None:
        await state.update_data(
            request_id=request_id,
            pending_product_text=text,
            drawing_path=drawing_path,
            dry_run=dry_run,
            state_updated_at=time.time(),
        )
        await state.set_state(IntakeForm.waiting_product_type)
        return {"status": "choose_product", "request_id": request_id, "source_text": text}

    return await _store_extracted_intake_result(
        state,
        request_id=request_id,
        extracted=extracted,
        drawing_path=drawing_path,
        dry_run=dry_run,
    )


async def _store_extracted_intake_result(
    state: FSMContext,
    request_id: int,
    extracted: dict[str, Any],
    drawing_path: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    extracted = dict(extracted)
    extracted["params"] = dict(extracted.get("params") or {})
    defaulted_variant = False
    if extracted.get("product_type") == registry.PRODUCT_AC_BOXES and not (
        extracted["params"].get("тип_короба") or extracted["params"].get("тип")
    ):
        extracted["params"]["тип_короба"] = "with_extension"
        defaulted_variant = True

    missing = list(extracted["missing"])
    for required_field in ("object_name", "quantity", "client_name", "delivery_date", "delivery_city"):
        if not extracted.get(required_field):
            missing.append(required_field)
    missing = list(dict.fromkeys(missing))
    product_missing = intake_rules.missing_for_confirmation(extracted)
    if product_missing is not None:
        missing = product_missing

    # Apply policy table: re-ask invalid/ambiguous fields; collect LLM-extracted critical fields.
    extracted_fields: dict[str, llm.ExtractedField] = extracted.get("extracted_fields") or {}
    llm_critical_fields: list[str] = []
    if extracted_fields:
        product_config = _product_config_for_data({"product_type": extracted["product_type"]})
        for field_name, field in extracted_fields.items():
            if field_name.startswith("params."):
                continue
            if not should_confirm(field, field_name, product_config):
                continue
            if not field.validated or field.reason in {"ambiguous", "conflict", "invalid_format"}:
                if field.value is not None and field_name not in missing:
                    missing.append(field_name)
            elif field.source == "llm" and field_name in product_config.critical_fields:
                if field_name not in missing:
                    llm_critical_fields.append(field_name)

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
        dry_run=dry_run,
        llm_critical_fields=llm_critical_fields,
        ac_box_variant_defaulted=defaulted_variant,
        missing_illustration_sent=False,
        state_updated_at=time.time(),
    )

    if missing:
        await state.set_state(IntakeForm.waiting_params)
        result: dict[str, Any] = {"status": "need_params", "missing": missing}
        if defaulted_variant:
            result["notice"] = AC_BOX_DEFAULT_VARIANT_NOTICE
            result["allow_without_extension_switch"] = True
        illustration = intake_rules.illustration_for_missing(extracted.get("product_type"), missing)
        if illustration is not None:
            result["illustration_path"] = str(illustration)
            await state.update_data(missing_illustration_sent=True)
        return _add_always_clickable_options(result, extracted)

    return await _request_order_confirmation(state)


async def continue_after_params(user_id: int, state: FSMContext, notify=None) -> dict[str, Any]:
    data = await state.get_data()
    contact_name = data.get("client_name") or "Клиент"
    contact_phone = data.get("client_phone")
    object_name = data.get("object_name") or "Объект не указан"
    product_type = data["product_type"]
    params = _build_excel_params(data)
    drawing_path = data.get("drawing_path")
    drawing_selection = data.get("drawing_selection")
    request_id = int(data["request_id"])
    order_meta = _build_order_meta(data)

    if not llm.is_material_supported(product_type, params):
        material = params.get("материал", "")
        await db.update_request(request_id, "completed", product_type=product_type)
        await state.clear()
        return {"status": "unsupported_material", "material": material}

    await db.save_request_draft(
        request_id=request_id,
        user_id=user_id,
        product_type=product_type,
        params=params,
        order_meta=order_meta,
        drawing_path=drawing_path,
    )

    if data.get("dry_run"):
        await db.update_request(request_id, "completed", product_type=product_type)
        await db.update_request_draft_status(request_id, "completed")
        await state.clear()
        return {
            "status": "dry_run_completed",
            "request_id": request_id,
            "product_type": product_type,
            "params": params,
            "order_meta": order_meta,
            "summary": _render_order_summary(data),
        }

    excel_status = excel.check_excel_available(product_type)
    if not excel_status.available:
        error_type = excel_status.error_type or "excel_unavailable"
        log_event(
            request_id=request_id,
            manager_id=user_id,
            product_id=product_type,
            stage="excel",
            result="failed",
            error_type=error_type,
        )
        logger.warning(
            "Excel preflight failed for request_id=%s user_id=%s product_type=%s: %s",
            request_id,
            user_id,
            product_type,
            excel_status.message,
        )
        await db.log_failure(user_id, request_id, error_type)
        await db.update_request(request_id, "error", error_type=error_type, product_type=product_type)
        return {
            "status": "error",
            "error_type": error_type,
            "request_id": request_id,
            "retry_action": RETRY_BUTTON_TEXT,
        }

    contact_result = await _run_step(
        user_id,
        request_id,
        "contacts",
        _get_or_create_contact_id,
        contact_name,
        contact_phone,
        operation_stage="contact",
    )
    if isinstance(contact_result, dict):
        return contact_result
    cancelled = await _stop_if_cancelled(request_id)
    if cancelled:
        return cancelled
    contact_id = int(contact_result)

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
        order_meta,
    )
    if step_result is not None:
        return step_result
    cancelled = await _stop_if_cancelled(request_id)
    if cancelled:
        return cancelled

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
        request_id,
    )
    if isinstance(row_result, dict):
        return row_result
    cancelled = await _stop_if_cancelled(request_id)
    if cancelled:
        return cancelled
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
        operation_stage="yougile_card",
    )
    if isinstance(step_result, dict):
        return step_result
    cancelled = await _stop_if_cancelled(request_id)
    if cancelled:
        return cancelled
    yougile_task_id = str(step_result)

    step_result = await _run_step(
        user_id,
        request_id,
        "yougile",
        yougile.attach_offer_pdf,
        yougile_task_id,
        pdf_path,
        operation_stage="yougile_pdf",
    )
    if isinstance(step_result, dict):
        return step_result
    cancelled = await _stop_if_cancelled(request_id)
    if cancelled:
        return cancelled
    yougile_offer_url = str(step_result)

    if drawing_path:
        step_result = await _run_step(
            user_id,
            request_id,
            "yougile",
            yougile.attach_drawing,
            yougile_task_id,
            drawing_path,
            operation_stage="yougile_drawing",
        )
        if isinstance(step_result, dict):
            return step_result
        cancelled = await _stop_if_cancelled(request_id)
        if cancelled:
            return cancelled
        if isinstance(drawing_selection, dict):
            step_result = await _run_step(
                user_id,
                request_id,
                "yougile",
                yougile.append_drawing_selection,
                yougile_task_id,
                drawing_selection,
                operation_stage="yougile_drawing_selection",
            )
            if isinstance(step_result, dict):
                return step_result
            cancelled = await _stop_if_cancelled(request_id)
            if cancelled:
                return cancelled

    cancelled = await _stop_if_cancelled(request_id)
    if cancelled:
        return cancelled
    acceptance = await _accept_order_artifacts(
        request_id=request_id,
        pdf_path=pdf_path,
        row=row,
        yougile_task_id=yougile_task_id,
        yougile_offer_url=yougile_offer_url,
        drawing_path=drawing_path,
        drawing_selection=drawing_selection if isinstance(drawing_selection, dict) else None,
    )
    if acceptance["acceptance_result"] != "accepted":
        error_type = "artifact_acceptance"
        await db.log_failure(user_id, request_id, error_type)
        await db.update_request(request_id, "error", error_type=error_type, product_type=product_type)
        logger.warning(
            "Request %s failed artifact acceptance: %s",
            request_id,
            acceptance["blockers"],
        )
        return {
            "status": "error",
            "error_type": error_type,
            "request_id": request_id,
            "retry_action": RETRY_BUTTON_TEXT,
            "selected_skills": acceptance["selected_skills"],
            "acceptance_result": acceptance["acceptance_result"],
            "blockers": acceptance["blockers"],
            "warnings": acceptance["warnings"],
        }

    cancelled = await _stop_if_cancelled(request_id)
    if cancelled:
        return cancelled
    await db.update_request(request_id, "completed", product_type=product_type, contact_id=contact_id)
    await db.update_request_draft_status(request_id, "completed")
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
        "selected_skills": acceptance["selected_skills"],
        "acceptance_result": acceptance["acceptance_result"],
        "artifact_manifest": acceptance["manifest"],
        "warnings": acceptance["warnings"],
    }


async def _accept_order_artifacts(
    *,
    request_id: int,
    pdf_path: str,
    row: int | None,
    yougile_task_id: str | None,
    yougile_offer_url: str | None,
    drawing_path: str | None,
    drawing_selection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    operations = await db.get_operation_log(request_id)
    required_stages = ["contact", "excel", "sheets", "yougile_card", "yougile_pdf"]
    if drawing_path:
        required_stages.append("yougile_drawing")

    blockers: list[str] = []
    warnings: list[str] = []
    pdf_render: dict[str, Any] = {"checked": False}
    pdf = Path(pdf_path)
    if not pdf.exists() or pdf.stat().st_size <= 0:
        blockers.append(f"missing_pdf:{pdf_path}")
    else:
        render_check = _check_pdf_renderable(pdf)
        pdf_render = render_check["manifest"]
        if render_check["blocker"]:
            blockers.append(render_check["blocker"])
        if render_check["warning"]:
            warnings.append(render_check["warning"])
    if row is None:
        blockers.append("missing_sheets_row")
    if not yougile_task_id:
        blockers.append("missing_yougile_task")
    if not yougile_offer_url:
        blockers.append("missing_yougile_pdf_url")
    if drawing_path and not Path(drawing_path).exists():
        warnings.append(f"drawing_source_missing:{drawing_path}")
    if drawing_path and not drawing_selection:
        warnings.append("drawing_selection_missing")
    if drawing_path and pdf.exists() and pdf.stat().st_size > 0:
        drawing_visual = _check_drawing_visible_in_pdf(pdf, Path(drawing_path))
        if drawing_visual["blocker"]:
            blockers.append(drawing_visual["blocker"])
        if drawing_visual["warning"]:
            warnings.append(drawing_visual["warning"])
    else:
        drawing_visual = {"manifest": {"checked": False, "reason": "drawing not required"}}
    excel_artifacts = _read_excel_artifact_manifest(pdf_path)
    drawing_excel_placement = excel_artifacts.get("drawing_excel_placement")
    if drawing_path and drawing_excel_placement is None:
        warnings.append("drawing_excel_manifest_missing")
    if isinstance(drawing_excel_placement, dict) and drawing_excel_placement.get("inserted") is False:
        blockers.append(f"drawing_not_inserted_in_excel:{drawing_excel_placement.get('reason', 'unknown')}")
    if isinstance(drawing_excel_placement, dict) and drawing_excel_placement.get("inserted") is True:
        placement_blocker = _check_drawing_excel_placement(drawing_excel_placement)
        if placement_blocker:
            blockers.append(placement_blocker)

    accepted_stages = {
        str(item["stage"])
        for item in operations
        if item.get("status") in {"completed", "already_exists"}
    }
    for stage in required_stages:
        if stage not in accepted_stages:
            blockers.append(f"missing_operation:{stage}")

    manifest = {
        "pdf_path": pdf_path,
        "sheets_row": row,
        "yougile_task_id": yougile_task_id,
        "yougile_offer_url": yougile_offer_url,
        "drawing_required": bool(drawing_path),
        "drawing_path": drawing_path,
        "drawing_selection": drawing_selection,
        "drawing_visual": drawing_visual["manifest"],
        "drawing_excel_placement": drawing_excel_placement,
        "required_stages": required_stages,
        "accepted_stages": sorted(accepted_stages),
        "pdf_render": pdf_render,
    }
    return {
        "selected_skills": RUNTIME_ACCEPTANCE_SKILLS,
        "acceptance_result": "accepted" if not blockers else "needs_rework",
        "manifest": manifest,
        "blockers": blockers,
        "warnings": warnings,
    }


def _read_excel_artifact_manifest(pdf_path: str) -> dict[str, Any]:
    manifest_path = excel._artifact_manifest_path(pdf_path)
    if not manifest_path.exists():
        return {}
    try:
        import json

        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        logger.warning("Could not read Excel artifact manifest: %s", manifest_path, exc_info=True)
        return {}


def _check_drawing_excel_placement(drawing_excel_placement: dict[str, Any]) -> str | None:
    placement = drawing_excel_placement.get("placement")
    anchor = drawing_excel_placement.get("anchor")
    if not isinstance(placement, dict) or not isinstance(anchor, dict):
        return "drawing_excel_placement_invalid"
    try:
        left = float(placement["left"])
        top = float(placement["top"])
        width = float(placement["width"])
        height = float(placement["height"])
        anchor_left = float(anchor["left"])
        anchor_top = float(anchor["top"])
        anchor_width = float(anchor["width"])
        anchor_height = float(anchor["height"])
    except (KeyError, TypeError, ValueError):
        return "drawing_excel_placement_invalid"
    if width <= 0 or height <= 0:
        return "drawing_excel_placement_invalid"
    tolerance = 1.0
    if left < anchor_left - tolerance or top < anchor_top - tolerance:
        return "drawing_excel_placement_outside_anchor"
    if left + width > anchor_left + anchor_width + tolerance:
        return "drawing_excel_placement_outside_anchor"
    if top + height > anchor_top + anchor_height + tolerance:
        return "drawing_excel_placement_outside_anchor"

    image_ratio = drawing_excel_placement.get("image_aspect_ratio")
    placement_ratio = drawing_excel_placement.get("placement_aspect_ratio")
    if image_ratio and placement_ratio:
        try:
            image_ratio_float = float(image_ratio)
            placement_ratio_float = float(placement_ratio)
        except (TypeError, ValueError):
            return "drawing_excel_aspect_ratio_invalid"
        if image_ratio_float > 0:
            drift = abs(placement_ratio_float - image_ratio_float) / image_ratio_float
            if drift > 0.05:
                return "drawing_excel_aspect_ratio_distorted"
    for zone in drawing_excel_placement.get("forbidden_zones") or []:
        if not isinstance(zone, dict):
            continue
        if _rectangles_overlap(
            {"left": left, "top": top, "width": width, "height": height},
            zone,
        ):
            zone_name = str(zone.get("name") or "unknown")
            return f"drawing_overlaps_offer_content:{zone_name}"
    return None


def _rectangles_overlap(first: dict[str, Any], second: dict[str, Any]) -> bool:
    try:
        first_left = float(first["left"])
        first_top = float(first["top"])
        first_right = first_left + float(first["width"])
        first_bottom = first_top + float(first["height"])
        second_left = float(second["left"])
        second_top = float(second["top"])
        second_right = second_left + float(second["width"])
        second_bottom = second_top + float(second["height"])
    except (KeyError, TypeError, ValueError):
        return False
    return first_left < second_right and first_right > second_left and first_top < second_bottom and first_bottom > second_top


def _check_pdf_renderable(pdf_path: Path) -> dict[str, Any]:
    if drawing_selector.fitz is None:
        return {
            "blocker": "pdf_render_unavailable:PyMuPDF",
            "warning": None,
            "manifest": {"checked": False, "reason": "PyMuPDF unavailable"},
        }
    try:
        with drawing_selector.fitz.open(pdf_path) as doc:
            page_count = int(doc.page_count)
            if page_count <= 0:
                return {
                    "blocker": f"pdf_has_no_pages:{pdf_path}",
                    "warning": None,
                    "manifest": {"checked": True, "page_count": page_count, "rendered_first_page": False},
                }
            page = doc.load_page(0)
            pix = page.get_pixmap(matrix=drawing_selector.fitz.Matrix(0.25, 0.25), alpha=False)
            rendered = pix.width > 0 and pix.height > 0
            if not rendered:
                return {
                    "blocker": f"pdf_first_page_blank_render:{pdf_path}",
                    "warning": None,
                    "manifest": {
                        "checked": True,
                        "page_count": page_count,
                        "rendered_first_page": False,
                        "width": pix.width,
                        "height": pix.height,
                    },
                }
            return {
                "blocker": None,
                "warning": None,
                "manifest": {
                    "checked": True,
                    "page_count": page_count,
                    "rendered_first_page": True,
                    "width": pix.width,
                    "height": pix.height,
                },
            }
    except Exception as exc:
        return {
            "blocker": f"pdf_not_renderable:{pdf_path}:{type(exc).__name__}",
            "warning": None,
            "manifest": {"checked": True, "rendered_first_page": False, "error": str(exc)},
        }


def _check_drawing_visible_in_pdf(pdf_path: Path, drawing_path: Path) -> dict[str, Any]:
    if drawing_selector.fitz is None:
        return {
            "blocker": "drawing_visual_qa_unavailable:PyMuPDF",
            "warning": None,
            "manifest": {"checked": False, "reason": "PyMuPDF unavailable"},
        }
    try:
        from PIL import Image, ImageChops, ImageStat
    except Exception:
        return {
            "blocker": None,
            "warning": "drawing_visual_qa_unavailable:Pillow",
            "manifest": {"checked": False, "reason": "Pillow unavailable"},
        }

    try:
        with Image.open(drawing_path) as drawing_image:
            drawing_rgb = drawing_image.convert("RGB")
    except Exception as exc:
        return {
            "blocker": None,
            "warning": f"drawing_visual_qa_unavailable:drawing_open_failed:{type(exc).__name__}",
            "manifest": {"checked": False, "reason": str(exc)},
        }

    try:
        with drawing_selector.fitz.open(pdf_path) as doc:
            if int(doc.page_count) <= 0:
                return {
                    "blocker": f"drawing_visual_pdf_has_no_pages:{pdf_path}",
                    "warning": None,
                    "manifest": {"checked": True, "found": False, "reason": "PDF has no pages"},
                }
            page = doc.load_page(0)
            pix = page.get_pixmap(matrix=drawing_selector.fitz.Matrix(1, 1), alpha=False)
        page_image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    except Exception as exc:
        return {
            "blocker": None,
            "warning": f"drawing_visual_qa_unavailable:pdf_render_failed:{type(exc).__name__}",
            "manifest": {"checked": False, "reason": str(exc)},
        }

    found, score = _image_contains_thumbnail(page_image, drawing_rgb)
    manifest = {
        "checked": True,
        "found": found,
        "score": score,
        "page_size": page_image.size,
        "drawing_size": drawing_rgb.size,
    }
    if not found:
        return {
            "blocker": f"drawing_not_visible_in_pdf:{drawing_path}",
            "warning": None,
            "manifest": manifest,
        }
    return {"blocker": None, "warning": None, "manifest": manifest}


def _image_contains_thumbnail(page_image: Any, drawing_image: Any) -> tuple[bool, float | None]:
    from PIL import Image, ImageChops, ImageStat

    page = page_image.convert("RGB")
    drawing = drawing_image.convert("RGB")
    if page.width <= 0 or page.height <= 0 or drawing.width <= 0 or drawing.height <= 0:
        return False, None

    max_page_side = 900
    page_scale = min(max_page_side / max(page.width, page.height), 1.0)
    if page_scale < 1.0:
        page = page.resize((max(1, int(page.width * page_scale)), max(1, int(page.height * page_scale))))

    drawing_ratio = drawing.width / drawing.height
    candidate_heights = [
        int(page.height * ratio)
        for ratio in (0.12, 0.18, 0.24, 0.32, 0.42, 0.55)
    ]
    best_score: float | None = None
    for height in candidate_heights:
        width = int(height * drawing_ratio)
        if width < 8 or height < 8 or width > page.width or height > page.height:
            continue
        candidate = drawing.resize((width, height), Image.Resampling.BILINEAR)
        stride = max(6, min(width, height) // 4)
        for top in range(0, page.height - height + 1, stride):
            for left in range(0, page.width - width + 1, stride):
                crop = page.crop((left, top, left + width, top + height))
                diff = ImageChops.difference(crop, candidate)
                stat = ImageStat.Stat(diff)
                score = float(sum(stat.mean) / len(stat.mean))
                if best_score is None or score < best_score:
                    best_score = score
                if score <= 18.0:
                    return True, score
    return False, best_score


async def resume_draft(
    user_id: int,
    state: FSMContext,
    request_id: int | None = None,
    notify=None,
) -> dict[str, Any]:
    draft = await db.get_request_draft(request_id) if request_id is not None else await db.get_latest_request_draft(user_id)
    if draft is None or int(draft["user_id"]) != int(user_id) or draft.get("status") != "draft":
        return {"status": "no_draft"}

    await _restore_state_from_draft(state, draft)
    await state.set_state(IntakeForm.waiting_confirm)
    return await continue_after_params(user_id, state, notify=notify)


async def _restore_state_from_draft(state: FSMContext, draft: dict[str, Any]) -> None:
    order_meta = dict(draft.get("order_meta") or {})
    params = dict(draft.get("params") or {})
    await state.update_data(
        request_id=int(draft["request_id"]),
        product_type=draft["product_type"],
        params=params,
        missing=[],
        client_name=order_meta.get("client_name"),
        client_phone=order_meta.get("client_phone"),
        object_name=order_meta.get("object_name"),
        quantity=order_meta.get("quantity") or params.get("количество"),
        delivery_date=order_meta.get("delivery_date"),
        delivery_city=order_meta.get("delivery_city"),
        retry_counts={},
        drawing_path=draft.get("drawing_path"),
        defaults_confirmed=True,
        dry_run=False,
        state_updated_at=time.time(),
    )


async def _maybe_continue_after_collection(user_id: int, state: FSMContext, notify=None) -> dict[str, Any]:
    data = await state.get_data()
    if _requires_defaults_confirmation(data) and not data.get("defaults_confirmed"):
        await state.set_state(IntakeForm.waiting_defaults_confirm)
        return {"status": "confirm_defaults", "summary": _render_defaults_summary(data)}
    if not data.get("dry_run") and not data.get("drawing_confirmed") and not data.get("drawing_path"):
        await state.set_state(IntakeForm.waiting_drawing_decision)
        await state.update_data(state_updated_at=time.time())
        return {"status": "ask_drawing"}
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
        if "размеры_короба" in missing and _is_yes_answer(answer) and params.get("_dimensions_order_unconfirmed"):
            params.pop("_dimensions_order_unconfirmed", None)
            progress_made = True

        if _apply_ordered_ac_box_dimensions_answer(answer, missing, params):
            progress_made = True

        if _apply_contextual_missing_hints(answer, missing, data, params):
            progress_made = True

        unresolved: list[str] = []
        for item in missing:
            if item in ("object_name", "client_name", "client_phone", "quantity", "delivery_date", "delivery_city"):
                if not data.get(item):
                    unresolved.append(item)
            elif item == "размеры_короба":
                if params.get("_dimensions_order_unconfirmed") or not _ac_box_dimensions_are_filled(params):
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
        delivery_city = llm._extract_delivery_city(answer)
        if not delivery_city and _looks_like_company_answer(answer):
            missing.insert(0, param_name)
        else:
            extra["delivery_city"] = delivery_city or answer
    elif param_name == "размеры_короба":
        extracted_params = llm._extract_params_from_text(answer, data.get("product_type")) or {}
        if extracted_params:
            params.update(extracted_params)
        if _is_yes_answer(answer) or _ac_box_dimensions_are_filled(params):
            params.pop("_dimensions_order_unconfirmed", None)
        if params.get("_dimensions_order_unconfirmed") or not _ac_box_dimensions_are_filled(params):
            missing.insert(0, param_name)
    elif param_name == "толщина_кассеты":
        params = intake_rules.set_ac_box_cassette_thickness(params, answer)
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


async def apply_edit_value(state: FSMContext, answer: str) -> dict[str, Any]:
    data = await state.get_data()
    field_name = data.get("edit_field")
    if not isinstance(field_name, str) or not field_name:
        return {"status": "need_edit_field"}

    params = dict(data.get("params", {}))
    extra: dict[str, Any] = {"edit_field": None, "state_updated_at": time.time()}

    if field_name == "object_name":
        extra["object_name"] = llm._extract_object_name(answer) or answer
    elif field_name == "client_name":
        extra["client_name"] = llm._extract_client_name(answer) or answer
    elif field_name == "client_phone":
        extra["client_phone"] = answer.strip()
    elif field_name == "quantity":
        extra["quantity"] = llm._extract_quantity(answer) or answer.strip()
    elif field_name == "delivery_date":
        delivery_date = llm._extract_delivery_date(answer) or answer.strip()
        if parse_date_str(delivery_date) is None:
            return {"status": "invalid_date", "param_name": field_name}
        extra["delivery_date"] = delivery_date
    elif field_name == "delivery_city":
        extra["delivery_city"] = llm._extract_delivery_city(answer) or answer.strip()
    elif field_name == "высота_общая":
        digits = "".join(ch for ch in answer if ch.isdigit())
        if not digits:
            return {"status": "invalid_number", "param_name": field_name}
        params[field_name] = digits
        extra["params"] = params
    elif field_name == "цвет":
        params[field_name] = llm.normalize_color(answer) or _normalize_color_value(answer)
        extra["params"] = params
    elif field_name == "толщина_кассеты":
        params = intake_rules.set_ac_box_cassette_thickness(params, answer)
        extra["params"] = params
    else:
        extracted_params = llm._extract_params_from_text(answer, data.get("product_type")) or {}
        params[field_name] = extracted_params.get(field_name) or answer.strip()
        extra["params"] = params

    await state.update_data(**extra)
    return {"status": "ready"}


async def handle_drawing_without_text(state: FSMContext, drawing_path: str) -> dict[str, Any]:
    await state.set_state(IntakeForm.waiting_drawing)
    await state.update_data(drawing_path=drawing_path, state_updated_at=time.time())
    return {"status": "pending_drawing", "drawing_path": drawing_path}


def _select_drawing_for_state(
    data: dict[str, Any],
    drawing_path: str,
    page_number: int | None = None,
) -> drawing_selector.DrawingSelection:
    return drawing_selector.select_drawing(
        drawing_path,
        str(data.get("product_type") or "unknown product"),
        page_number=page_number,
    )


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
        await db.update_request_draft_status(int(request_id), "cancelled")
    await state.clear()
    return {"status": "cancelled_manual", "request_id": request_id}


async def _request_was_cancelled(request_id: int) -> bool:
    request = await db.get_request(request_id)
    return request is not None and request.get("status") == "cancelled_manual"


async def _stop_if_cancelled(request_id: int) -> dict[str, Any] | None:
    if await _request_was_cancelled(request_id):
        return {"status": "cancelled_manual", "request_id": request_id}
    return None


async def _run_step(
    user_id: int,
    request_id: int,
    error_type: str,
    func,
    *args,
    operation_stage: str | None = None,
) -> Any:
    started_at = time.perf_counter()
    product_type = _product_type_from_step_args(error_type, func, args)
    stage = operation_stage or error_type
    completed_operation = await db.get_latest_completed_operation(request_id, stage)
    if completed_operation is not None and _can_reuse_completed_step(stage, args):
        external_id = completed_operation.get("external_id")
        log_event(
            request_id=request_id,
            manager_id=user_id,
            product_id=product_type,
            stage=stage,
            result="skipped",
            duration_ms=elapsed_ms(started_at, time.perf_counter()),
        )
        await db.log_operation(
            request_id=request_id,
            stage=stage,
            status="skipped",
            external_id=external_id,
        )
        return _step_result_from_external_id(stage, external_id)
    try:
        result = await func(*args)
        log_event(
            request_id=request_id,
            manager_id=user_id,
            product_id=product_type,
            stage=stage,
            result="success",
            duration_ms=elapsed_ms(started_at, time.perf_counter()),
        )
        await db.log_operation(
            request_id=request_id,
            stage=stage,
            status="completed",
            external_id=_external_id_from_step_result(error_type, result),
        )
        return result
    except Exception:
        log_event(
            request_id=request_id,
            manager_id=user_id,
            product_id=product_type,
            stage=stage,
            result="failed",
            duration_ms=elapsed_ms(started_at, time.perf_counter()),
            error_type=error_type,
        )
        logger.exception("Step '%s' failed for request_id=%s user_id=%s", error_type, request_id, user_id)
        await db.log_operation(request_id=request_id, stage=stage, status="failed")
        await db.log_failure(user_id, request_id, error_type)
        await db.update_request(request_id, "error", error_type=error_type)
        return {
            "status": "error",
            "error_type": error_type,
            "request_id": request_id,
            "retry_action": RETRY_BUTTON_TEXT,
        }


async def _get_or_create_contact_id(contact_name: str, contact_phone: str | None) -> int:
    contact = await contacts.search_contact(contact_name)
    if contact is None:
        return int(await contacts.create_contact(contact_name, contact_phone))
    return int(contact["id"])


def _fields_found(extracted: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for key in ("product_type", "client_name", "client_phone", "object_name", "quantity", "delivery_date", "delivery_city"):
        if extracted.get(key):
            found.append(key)
    for param_name, value in (extracted.get("params") or {}).items():
        if value:
            found.append(f"params.{param_name}")
    return found


def _product_type_from_step_args(error_type: str, func, args: tuple[Any, ...]) -> str | None:
    if error_type == "excel" and args and isinstance(args[0], str):
        return args[0]
    if error_type == "yougile" and getattr(func, "__name__", "") == "create_card" and args and isinstance(args[0], str):
        return args[0]
    if error_type == "sheets" and len(args) >= 3 and isinstance(args[2], str):
        return args[2]
    return None


def _external_id_from_step_result(error_type: str, result: Any) -> str | None:
    if error_type == "excel":
        return None
    if result in (None, ""):
        return None
    if isinstance(result, (str, int)):
        return str(result)
    if isinstance(result, dict):
        for key in ("id", "row", "task_id", "yougile_task_id"):
            value = result.get(key)
            if value not in (None, ""):
                return str(value)
    return None


def _can_reuse_completed_step(stage: str, args: tuple[Any, ...]) -> bool:
    if stage == "excel":
        if len(args) >= 4 and args[3]:
            return Path(str(args[3])).exists()
        return False
    return True


def _step_result_from_external_id(stage: str, external_id: Any) -> Any:
    if stage == "excel":
        return None
    if external_id in (None, ""):
        return None
    if stage == "sheets":
        return int(external_id)
    return str(external_id)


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
    elif status == "choose_product":
        await message.answer(
            "Не уверен, на какой продукт оформить заявку. Выберите продукт кнопкой или ответьте текстом/голосом, например: «короба кондиционеров».",
            reply_markup=_build_product_choice_keyboard(),
        )
    elif status == "need_params":
        missing = result.get("missing", [])
        if missing:
            text = _render_missing_prompt(missing)
            if result.get("notice"):
                text = f"{result['notice']}\n\n{text}"
            options = _field_options_for_response(result)
            include_switch = bool(result.get("allow_without_extension_switch"))
            reply_markup = (
                _build_field_option_keyboard(
                    options,
                    edit=False,
                    include_without_extension_switch=include_switch,
                )
                if options or include_switch
                else None
            )
            parse_mode = "HTML" if result.get("notice") else None
            notices = [option.missing_notice for option in options if option.missing_notice]
            if notices:
                text = "\n\n".join([*notices, text])
                parse_mode = "HTML"
            illustration = result.get("illustration_path")
            if illustration and Path(illustration).exists():
                await message.answer_photo(
                    FSInputFile(illustration),
                    caption=text,
                    reply_markup=reply_markup,
                    parse_mode=parse_mode,
                )
            else:
                await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)
    elif status == "invalid_date":
        await message.answer("Неверный формат даты. Используйте ДД.ММ.ГГГГ.")
    elif status == "confirm_defaults":
        await message.answer(result["summary"], reply_markup=_build_defaults_keyboard())
    elif status == "confirm_order":
        summary = result["summary"]
        if result.get("notice"):
            summary = f"{result['notice']}\n\n{summary}"
        illustration = result.get("illustration_path")
        confirm_options = _field_options_for_response(result)
        confirm_keyboard = _build_confirm_keyboard(confirm_options)
        if illustration and Path(illustration).exists():
            await message.answer_photo(
                FSInputFile(illustration),
                caption=summary,
                reply_markup=confirm_keyboard,
                parse_mode="HTML" if result.get("notice") else None,
            )
        else:
            await message.answer(
                summary,
                reply_markup=confirm_keyboard,
                parse_mode="HTML" if result.get("notice") else None,
            )
    elif status == "ask_drawing":
        await message.answer("Есть чертёж для этой заявки?", reply_markup=_build_drawing_decision_keyboard())
    elif status == "too_many_ac_box_positions":
        await message.answer(
            "В одном расчёте можно посчитать до 3 разных размеров коробов. "
            "Разделите заявку: первые 3 размера отдельным расчётом, остальные — новым расчётом."
        )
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
    elif status == "dry_run_completed":
        await message.answer(
            "Dry-run завершён: внешние сервисы не вызывались.\n\n"
            + str(result.get("summary") or "")
        )
    elif status == "no_draft":
        await message.answer("Незавершённых заявок для восстановления не найдено.")
    elif status == "cancelled_manual":
        await message.answer("Заявка отменена. Можно отправить новую заявку.")
    elif status == "error":
        acceptance_report = _render_artifact_acceptance_report(result)
        admin_text = (
            "Ошибка при обработке заявки.\n"
            f"Пользователь: {message.from_user.id}\n"
            f"request_id: {result.get('request_id')}\n"
            f"Этап: {result.get('error_type')}"
        )
        if acceptance_report:
            admin_text = f"{admin_text}\n\n{acceptance_report}"
        await _notify_admin(
            message.bot,
            admin_text,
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


@router.message(Command("cancelall"))
async def on_cancel_all(message: Message, state: FSMContext) -> None:
    user_id = message.from_user.id
    await state.clear()
    cancelled = await db.cancel_all_active_requests(user_id)
    if cancelled:
        await message.answer(f"Все заявки сброшены ({cancelled} шт.). Можно отправить новую заявку.")
    else:
        await message.answer("Активных заявок не было. Можно отправить новую заявку.")


@router.message(IntakeForm.waiting_params, F.text)
async def on_waiting_param(message: Message, state: FSMContext) -> None:
    await _handle_waiting_param_input(message, state, message.text or "")


@router.message(IntakeForm.waiting_product_type, F.text)
async def on_waiting_product_type_text(message: Message, state: FSMContext) -> None:
    product = _resolve_product_choice_text(message.text or "")
    if product is None:
        await message.answer(
            "Не понял продукт. Можно нажать кнопку или написать/сказать название продукта, например: «короба кондиционеров».",
            reply_markup=_build_product_choice_keyboard(),
        )
        return
    await _continue_after_product_choice(message.from_user.id, state, product, message)


async def _handle_waiting_param_input(message: Message, state: FSMContext, text: str) -> None:
    result = await answer_missing_param(state, text)
    if result["status"] == "invalid_date":
        await message.answer("Неверный формат даты. Используйте ДД.ММ.ГГГГ.")
        return
    if result["status"] == "invalid_number":
        await message.answer("Укажите значение числом.")
        return
    if result["status"] == "need_params" and result.get("missing"):
        text = _render_missing_prompt(result["missing"])
        if result.get("notice"):
            text = f"{result['notice']}\n\n{text}"
        data = await state.get_data()
        options = _field_options_for_response(result, data)
        include_switch = intake_rules.ac_box_variant_switch_allowed(data)
        reply_markup = (
            _build_field_option_keyboard(
                options,
                edit=False,
                include_without_extension_switch=include_switch,
            )
            if options or include_switch
            else None
        )
        parse_mode = None
        notices = [option.missing_notice for option in options if option.missing_notice]
        if notices:
            text = "\n\n".join([*notices, text])
            parse_mode = "HTML"
        await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)
        return

    confirmation = await _request_order_confirmation(state)
    await _send_intake_response(message, confirmation)


async def _offer_resume_if_needed(message: Message, state: FSMContext, pending_text: str) -> bool:
    draft = await db.get_latest_request_draft(message.from_user.id)
    if draft is None:
        return False
    await state.update_data(
        pending_resume_request_id=int(draft["request_id"]),
        pending_intake_text=pending_text,
        state_updated_at=time.time(),
    )
    await state.set_state(IntakeForm.waiting_resume_confirm)
    await message.answer(
        f"Есть незавершённая заявка #{draft['request_id']} по продукту {draft['product_type']}. Продолжить её или начать новую?",
        reply_markup=_build_resume_keyboard(),
    )
    return True


async def _append_intake_text_part(state: FSMContext, text: str) -> None:
    data = await state.get_data()
    parts = list(data.get("intake_text_parts") or [])
    if text.strip():
        parts.append(text.strip())
    await state.update_data(
        intake_text_parts=parts,
        intake_collect_updated_at=time.monotonic(),
        state_updated_at=time.time(),
    )


async def _wait_for_stable_intake_text(state: FSMContext) -> bool:
    while True:
        data = await state.get_data()
        if data.get("intake_ready"):
            await state.update_data(intake_ready=False)
            return True
        updated_at = float(data.get("intake_collect_updated_at") or 0)
        elapsed = time.monotonic() - updated_at
        remaining = TEXT_INTAKE_COLLECT_SECONDS - elapsed
        if remaining <= 0:
            return True
        await asyncio.sleep(min(remaining, 0.5))


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_keep")
async def on_defaults_keep(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Выбрано: оставить значения по умолчанию")
    data = await state.get_data()
    params = dict(data.get("params", {}))
    product_config = _product_config_for_data(data)
    for field_name in product_config.defaults_confirmation_fields:
        params.setdefault(field_name, product_config.defaults[field_name])
    await state.update_data(params=params, defaults_confirmed=True, state_updated_at=time.time())
    final = await _maybe_continue_after_collection(
        callback.from_user.id,
        state,
        notify=_make_notify(callback.message),
    )
    if callback.message:
        await _send_intake_response(callback.message, final)


@router.callback_query(IntakeForm.waiting_resume_confirm, F.data == "resume_continue")
async def on_resume_continue(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Продолжаю")
    data = await state.get_data()
    request_id = data.get("pending_resume_request_id")
    result = await resume_draft(
        callback.from_user.id,
        state,
        request_id=int(request_id) if request_id is not None else None,
        notify=_make_notify(callback.message),
    )
    if callback.message:
        await _send_intake_response(callback.message, result)


@router.callback_query(IntakeForm.waiting_resume_confirm, F.data == "resume_new")
async def on_resume_new(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Начинаю новую")
    data = await state.get_data()
    pending_text = str(data.get("pending_intake_text") or "").strip()
    await state.clear()
    if not pending_text:
        if callback.message:
            await callback.message.answer("Отправьте новую заявку текстом или голосом.")
        return
    result = await start_intake_flow(
        callback.from_user.id,
        pending_text,
        state,
        notify=_make_notify(callback.message),
    )
    if callback.message:
        await _send_intake_response(callback.message, result)


async def _continue_after_product_choice(
    manager_id: int,
    state: FSMContext,
    product: registry.ProductConfig,
    message: Message | None,
) -> None:
    data = await state.get_data()
    source_text = str(data.get("pending_product_text") or "").strip()
    request_id = int(data["request_id"])
    if message:
        await message.answer(_llm_processing_text(), reply_markup=_build_processing_keyboard())
    llm_started_at = time.perf_counter()
    try:
        extracted = await llm.extract_params(source_text, product_type=product.display_name)
    except Exception:
        duration_ms = elapsed_ms(llm_started_at, time.perf_counter())
        log_event(
            request_id=request_id,
            manager_id=manager_id,
            product_id=product.display_name,
            stage="llm",
            result="failed",
            duration_ms=duration_ms,
            error_type="llm",
        )
        logger.exception(
            "LLM extraction after product choice failed for request_id=%s user_id=%s",
            request_id,
            manager_id,
        )
        await db.log_failure(manager_id, request_id, "llm")
        await db.update_request(request_id, "error", error_type="llm", product_type=product.display_name)
        if message:
            await _send_intake_response(
                message,
                {
                    "status": "error",
                    "error_type": "llm",
                    "request_id": request_id,
                    "retry_action": RETRY_BUTTON_TEXT,
                },
            )
        return
    duration_ms = elapsed_ms(llm_started_at, time.perf_counter())
    log_event(
        request_id=request_id,
        manager_id=manager_id,
        product_id=extracted.get("product_type"),
        stage="llm",
        result="success",
        duration_ms=duration_ms,
        fields_found=_fields_found(extracted),
        fields_missing=list(extracted.get("missing") or []),
    )
    result = await _store_extracted_intake_result(
        state,
        request_id=request_id,
        extracted=extracted,
        drawing_path=data.get("drawing_path"),
        dry_run=bool(data.get("dry_run")),
    )
    if message:
        await _send_intake_response(message, result)


@router.callback_query(IntakeForm.waiting_product_type, F.data.startswith("select_product:"))
async def on_select_product(callback: CallbackQuery, state: FSMContext) -> None:
    product_id = callback.data.split(":", 1)[1]
    try:
        product = registry.get_product(product_id)
    except KeyError:
        await callback.answer("Неизвестный продукт", show_alert=True)
        return
    await callback.answer(f"Выбрано: продукт — {product.display_name}")
    await _continue_after_product_choice(callback.from_user.id, state, product, callback.message)


@router.callback_query(IntakeForm.waiting_confirm, F.data == "confirm_send")
async def on_confirm_send(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Запускаю расчёт")
    final = await _maybe_continue_after_collection(
        callback.from_user.id,
        state,
        notify=_make_notify(callback.message),
    )
    if callback.message:
        await _send_intake_response(callback.message, final)


@router.callback_query(IntakeForm.waiting_confirm, F.data == "confirm_edit")
@router.callback_query(IntakeForm.waiting_params, F.data == "confirm_edit")
async def on_confirm_edit(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await state.update_data(state_updated_at=time.time())
    if callback.message:
        await callback.message.answer(_render_edit_menu(data), reply_markup=_build_edit_keyboard(data))
    await callback.answer("Выберите поле")


@router.callback_query(IntakeForm.waiting_confirm, F.data.startswith("edit_field:"))
@router.callback_query(IntakeForm.waiting_params, F.data.startswith("edit_field:"))
async def on_edit_field(callback: CallbackQuery, state: FSMContext) -> None:
    field_name = str(callback.data or "").split(":", 1)[1]
    await state.update_data(edit_field=field_name, state_updated_at=time.time())
    await state.set_state(IntakeForm.waiting_edit_value)
    if callback.message:
        option = intake_rules.option_for_field(field_name)
        if option:
            await callback.message.answer(
                option.prompt,
                reply_markup=_build_field_option_keyboard(option, edit=True),
            )
        else:
            await callback.message.answer(f"Введите новое значение для поля «{_field_label(field_name)}».")
    await callback.answer("Жду значение")


@router.callback_query(IntakeForm.waiting_edit_value, F.data.startswith("edit_ac_box_variant_"))
async def on_edit_ac_box_variant(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    variant = intake_rules.option_value_from_callback(str(callback.data or "")) or "with_extension"
    params = intake_rules.set_ac_box_variant(params, variant)
    await state.update_data(params=params, edit_field=None, state_updated_at=time.time())
    if callback.message:
        confirmation = await _request_order_confirmation(state)
        await _send_intake_response(callback.message, confirmation)
    await callback.answer(_callback_selection_ack(str(callback.data or ""), "тип_короба", variant))


@router.callback_query(IntakeForm.waiting_edit_value, F.data.startswith("edit_ac_box_cassette_thickness_"))
async def on_edit_ac_box_cassette_thickness(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    value = intake_rules.option_value_from_callback(str(callback.data or "")) or "0.8"
    params = intake_rules.set_ac_box_cassette_thickness(params, value)
    await state.update_data(params=params, edit_field=None, state_updated_at=time.time())
    if callback.message:
        confirmation = await _request_order_confirmation(state)
        await _send_intake_response(callback.message, confirmation)
    await callback.answer(_callback_selection_ack(str(callback.data or ""), "толщина_кассеты", value))


@router.callback_query(IntakeForm.waiting_edit_value, F.data.startswith("edit_flex_bordure_variant_"))
async def on_edit_flex_bordure_variant(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    variant = intake_rules.option_value_from_callback(str(callback.data or "")) or "l_bordure"
    params = intake_rules.set_flexible_bordure_variant(params, variant)
    await state.update_data(params=params, edit_field=None, state_updated_at=time.time())
    if callback.message:
        confirmation = await _request_order_confirmation(state)
        await _send_intake_response(callback.message, confirmation)
    await callback.answer(_callback_selection_ack(str(callback.data or ""), "тип_бордюра", variant))


@router.callback_query(IntakeForm.waiting_edit_value, F.data.startswith("edit_flex_bordure_thickness_"))
async def on_edit_flex_bordure_thickness(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    value = intake_rules.option_value_from_callback(str(callback.data or "")) or "1.2"
    params = intake_rules.set_flexible_bordure_thickness(params, value)
    await state.update_data(params=params, edit_field=None, state_updated_at=time.time())
    if callback.message:
        confirmation = await _request_order_confirmation(state)
        await _send_intake_response(callback.message, confirmation)
    await callback.answer(_callback_selection_ack(str(callback.data or ""), "толщина_профиля", value))


@router.callback_query(IntakeForm.waiting_confirm, F.data == "edit_back")
async def on_edit_back(callback: CallbackQuery, state: FSMContext) -> None:
    confirmation = await _request_order_confirmation(state)
    if callback.message:
        await _send_intake_response(callback.message, confirmation)
    await callback.answer("Возвращаю проверку")


@router.callback_query(IntakeForm.waiting_confirm, F.data == "confirm_cancel")
async def on_confirm_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    previous_state = await state.get_state()
    await state.update_data(cancel_return_state=previous_state)
    await state.set_state(IntakeForm.waiting_cancel_confirm)
    if callback.message:
        await callback.message.answer("Отменить текущую заявку?", reply_markup=_build_cancel_keyboard())
    await callback.answer("Выбрано: отменить заявку")


@router.callback_query(IntakeForm.waiting_params, F.data.startswith("ac_box_variant_"))
async def on_ac_box_variant(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    variant = intake_rules.option_value_from_callback(str(callback.data or "")) or "with_extension"
    params = intake_rules.set_ac_box_variant(params, variant)
    await state.update_data(params=params, ac_box_variant_defaulted=False, state_updated_at=time.time())
    if callback.message:
        confirmation = await _request_order_confirmation(state)
        await _send_intake_response(callback.message, confirmation)
    await callback.answer(_callback_selection_ack(str(callback.data or ""), "тип_короба", variant))


@router.callback_query(IntakeForm.waiting_params, F.data.startswith("ac_box_cassette_thickness_"))
async def on_ac_box_cassette_thickness(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    value = intake_rules.option_value_from_callback(str(callback.data or "")) or "0.8"
    params = intake_rules.set_ac_box_cassette_thickness(params, value)
    await state.update_data(params=params, state_updated_at=time.time())
    if callback.message:
        confirmation = await _request_order_confirmation(state)
        await _send_intake_response(callback.message, confirmation)
    await callback.answer(_callback_selection_ack(str(callback.data or ""), "толщина_кассеты", value))


@router.callback_query(IntakeForm.waiting_confirm, F.data.startswith("flex_bordure_variant_"))
@router.callback_query(IntakeForm.waiting_params, F.data.startswith("flex_bordure_variant_"))
async def on_flex_bordure_variant(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    variant = intake_rules.option_value_from_callback(str(callback.data or "")) or "l_bordure"
    params = intake_rules.set_flexible_bordure_variant(params, variant)
    await state.update_data(params=params, state_updated_at=time.time())
    if callback.message:
        confirmation = await _request_order_confirmation(state)
        await _send_intake_response(callback.message, confirmation)
    await callback.answer(_callback_selection_ack(str(callback.data or ""), "тип_бордюра", variant))


@router.callback_query(IntakeForm.waiting_confirm, F.data.startswith("flex_bordure_thickness_"))
@router.callback_query(IntakeForm.waiting_params, F.data.startswith("flex_bordure_thickness_"))
async def on_flex_bordure_thickness(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    params = dict(data.get("params", {}))
    value = intake_rules.option_value_from_callback(str(callback.data or "")) or "1.2"
    params = intake_rules.set_flexible_bordure_thickness(params, value)
    await state.update_data(params=params, state_updated_at=time.time())
    if callback.message:
        confirmation = await _request_order_confirmation(state)
        await _send_intake_response(callback.message, confirmation)
    await callback.answer(_callback_selection_ack(str(callback.data or ""), "толщина_профиля", value))


@router.callback_query(IntakeForm.waiting_drawing_decision, F.data == "drawing_yes")
async def on_drawing_yes(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(IntakeForm.waiting_drawing_upload)
    await state.update_data(drawing_confirmed=False, state_updated_at=time.time())
    if callback.message:
        await callback.message.answer("Прикрепите чертёж файлом PDF, PNG или JPG.")
    await callback.answer("Жду файл")


@router.callback_query(IntakeForm.waiting_drawing_decision, F.data == "drawing_no")
async def on_drawing_no(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer("Продолжаю без чертежа")
    await state.update_data(drawing_confirmed=True, drawing_path=None, state_updated_at=time.time())
    final = await continue_after_params(
        callback.from_user.id,
        state,
        notify=_make_notify(callback.message),
    )
    if callback.message:
        await _send_intake_response(callback.message, final)


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_noop")
async def on_defaults_noop(callback: CallbackQuery) -> None:
    await callback.answer("Выбор уже на экране")


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_change_height")
async def on_defaults_change_height(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(default_change_queue=[], state_updated_at=time.time())
    await state.set_state(IntakeForm.waiting_default_height)
    if callback.message:
        await callback.message.answer("Укажите высоту общую в мм. Меньше 1200 мм ставить нельзя.")
    await callback.answer("Выбрано: изменить высоту")


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_change_color")
async def on_defaults_change_color(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(default_change_queue=[], state_updated_at=time.time())
    await state.set_state(IntakeForm.waiting_default_color)
    if callback.message:
        await callback.message.answer("Укажите цвет, например 9005 или RAL 7024.")
    await callback.answer("Выбрано: изменить цвет")


@router.callback_query(IntakeForm.waiting_defaults_confirm, F.data == "defaults_change_both")
async def on_defaults_change_both(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(default_change_queue=["color"], state_updated_at=time.time())
    await state.set_state(IntakeForm.waiting_default_height)
    if callback.message:
        await callback.message.answer("Укажите высоту общую в мм. Меньше 1200 мм ставить нельзя.")
    await callback.answer("Выбрано: изменить высоту и цвет")


@router.message(IntakeForm.waiting_default_height, F.text)
async def on_default_height(message: Message, state: FSMContext) -> None:
    raw_value = (message.text or "").strip()
    digits = "".join(ch for ch in raw_value if ch.isdigit())
    if not digits:
        await message.answer("Укажите высоту числом в мм.")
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
    final = await _maybe_continue_after_collection(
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
    final = await _maybe_continue_after_collection(
        message.from_user.id,
        state,
        notify=_make_notify(message),
    )
    await _send_intake_response(message, final)


@router.message(IntakeForm.waiting_edit_value, F.text)
async def on_edit_value(message: Message, state: FSMContext) -> None:
    await _handle_edit_value_input(message, state, message.text or "")


async def _handle_edit_value_input(message: Message, state: FSMContext, text: str) -> None:
    result = await apply_edit_value(state, text)
    if result["status"] == "invalid_date":
        await message.answer("Неверный формат даты. Используйте ДД.ММ.ГГГГ.")
        return
    if result["status"] == "need_edit_field":
        data = await state.get_data()
        await state.set_state(IntakeForm.waiting_confirm)
        await message.answer(_render_edit_menu(data), reply_markup=_build_edit_keyboard(data))
        return
    confirmation = await _request_order_confirmation(state)
    await _send_intake_response(message, confirmation)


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


@router.message(IntakeForm.waiting_drawing_upload, F.photo)
async def on_drawing_upload_photo(message: Message, bot: Bot, state: FSMContext) -> None:
    photo = message.photo[-1]
    file_info = await bot.get_file(photo.file_id)
    tmp_path = _drawing_target_path(message.from_user.id, ".jpg")
    await bot.download_file(file_info.file_path, destination=tmp_path)
    data = await state.get_data()
    selection = _select_drawing_for_state(data, tmp_path)
    await state.update_data(
        drawing_original_path=tmp_path,
        drawing_path=selection.selected_image_path,
        drawing_selection=selection.to_dict(),
        drawing_confirmed=True,
        state_updated_at=time.time(),
    )
    final = await continue_after_params(message.from_user.id, state, notify=_make_notify(message))
    await _send_intake_response(message, final)


@router.message(IntakeForm.waiting_drawing_upload, F.document)
async def on_drawing_upload_document(message: Message, bot: Bot, state: FSMContext) -> None:
    document: Document = message.document
    suffix = Path(document.file_name or "").suffix.lower()
    supported = {".pdf", ".png", ".jpg", ".jpeg"}
    if suffix not in supported:
        await message.answer("Поддерживаются чертежи в JPG, PNG или PDF.")
        return
    file_info = await bot.get_file(document.file_id)
    tmp_path = _drawing_target_path(message.from_user.id, suffix)
    await bot.download_file(file_info.file_path, destination=tmp_path)
    data = await state.get_data()
    selection = _select_drawing_for_state(data, tmp_path)
    if selection.fallback_needed:
        await state.update_data(
            drawing_original_path=tmp_path,
            drawing_selection=selection.to_dict(),
            drawing_confirmed=False,
            state_updated_at=time.time(),
        )
        await state.set_state(IntakeForm.waiting_drawing_page)
        await message.answer(
            f"В PDF {selection.page_count} страниц. Укажите номер страницы с чертежом для этого продукта."
        )
        return
    await state.update_data(
        drawing_original_path=tmp_path,
        drawing_path=selection.selected_image_path,
        drawing_selection=selection.to_dict(),
        drawing_confirmed=True,
        state_updated_at=time.time(),
    )
    final = await continue_after_params(message.from_user.id, state, notify=_make_notify(message))
    await _send_intake_response(message, final)


@router.message(IntakeForm.waiting_drawing_upload)
async def on_drawing_upload_other(message: Message) -> None:
    await message.answer("Прикрепите чертёж файлом PDF, PNG или JPG.")


@router.message(IntakeForm.waiting_drawing_page, F.text)
async def on_drawing_page(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    original_path = data.get("drawing_original_path")
    digits = "".join(ch for ch in (message.text or "") if ch.isdigit())
    if not original_path or not digits:
        await message.answer("Укажите номер страницы числом.")
        return
    try:
        selection = _select_drawing_for_state(data, str(original_path), page_number=int(digits))
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await state.update_data(
        drawing_path=selection.selected_image_path,
        drawing_selection=selection.to_dict(),
        drawing_confirmed=True,
        state_updated_at=time.time(),
    )
    final = await continue_after_params(message.from_user.id, state, notify=_make_notify(message))
    await _send_intake_response(message, final)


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
    if await _offer_resume_if_needed(message, state, text):
        return
    await message.answer(_llm_processing_text(), reply_markup=_build_processing_keyboard())
    result = await start_intake_flow(
        message.from_user.id,
        text,
        state,
        notify=_make_notify(message),
    )
    await _send_intake_response(message, result)


@router.message(Command("dryrun"))
async def on_dryrun(message: Message, state: FSMContext) -> None:
    if int(message.from_user.id) != config.ADMIN_TELEGRAM_ID:
        await message.answer("Нет доступа.")
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Пример: /dryrun Тип продукта: Короба. Объект: ...")
        return

    await message.answer(_llm_processing_text(), reply_markup=_build_processing_keyboard())
    result = await start_intake_flow(
        message.from_user.id,
        parts[1].strip(),
        state,
        dry_run=True,
    )
    await _send_intake_response(message, result)


@router.message(Command("resume"))
async def on_resume(message: Message, state: FSMContext) -> None:
    parts = (message.text or "").split(maxsplit=1)
    request_id = None
    if len(parts) > 1 and parts[1].strip().isdigit():
        request_id = int(parts[1].strip())

    result = await resume_draft(
        message.from_user.id,
        state,
        request_id=request_id,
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


@router.message(IntakeForm.waiting_product_type, F.voice)
async def on_waiting_product_type_voice(message: Message, bot: Bot, state: FSMContext) -> None:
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
    product = _resolve_product_choice_text(text)
    if product is None:
        await message.answer(
            "Не понял продукт. Можно нажать кнопку или сказать название продукта ещё раз, например: «короба кондиционеров».",
            reply_markup=_build_product_choice_keyboard(),
        )
        return
    await _continue_after_product_choice(message.from_user.id, state, product, message)


@router.message(IntakeForm.waiting_edit_value, F.voice)
async def on_edit_value_voice(message: Message, bot: Bot, state: FSMContext) -> None:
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
    await _handle_edit_value_input(message, state, text)


@router.callback_query(F.data == "retry")
async def on_retry(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if not data.get("request_id") or not data.get("product_type"):
        draft = await db.get_latest_request_draft(callback.from_user.id)
        if draft is None:
            await callback.answer("Нет активной заявки для повтора.", show_alert=True)
            return
        await _restore_state_from_draft(state, draft)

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
    user_id = message.from_user.id
    async with intake_start_lock(user_id):
        current = await state.get_state()
        if current is not None:
            await _append_intake_text_part(state, message.text or "")
            return
        await state.set_state(IntakeForm.waiting_intake_collect)
        await _append_intake_text_part(state, message.text or "")
    await message.answer(
        "📋 Принимаю заявку. Отправьте все данные и нажмите Готово.",
        reply_markup=_build_intake_collecting_keyboard(),
    )
    if not await _wait_for_stable_intake_text(state):
        return
    current = await state.get_state()
    if current not in (IntakeForm.waiting_intake_collect, IntakeForm.waiting_intake_collect.state):
        return
    data = await state.get_data()
    combined_text = "\n".join(str(part) for part in data.get("intake_text_parts") or []).strip()
    await state.update_data(intake_text_parts=[], intake_collect_updated_at=None)
    if await _offer_resume_if_needed(message, state, combined_text):
        return
    if _is_navigation_intent(combined_text):
        await state.clear()
        await message.answer("Отправьте данные по заявке текстом или голосом.")
        return
    await message.answer(_llm_processing_text(), reply_markup=_build_processing_keyboard())
    result = await start_intake_flow(
        message.from_user.id,
        combined_text,
        state,
        notify=_make_notify(message),
    )
    await _send_intake_response(message, result)


@router.message(IntakeForm.waiting_intake_collect, F.text & ~F.text.startswith("/"))
async def on_collecting_intake_text(message: Message, state: FSMContext) -> None:
    await _append_intake_text_part(state, message.text or "")


@router.callback_query(IntakeForm.waiting_intake_collect, F.data == "intake_ready")
async def on_intake_ready(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(intake_ready=True)
    await callback.answer("Обрабатываю...")


@router.callback_query(IntakeForm.waiting_cancel_confirm, F.data == "cancel_confirm_yes")
async def on_cancel_confirm_yes(callback: CallbackQuery, state: FSMContext) -> None:
    await cancel_flow(state)
    if callback.message:
        await callback.message.answer("Заявка отменена.")
    await callback.answer("Отменено")


@router.callback_query(F.data == "cancel_processing")
async def on_cancel_processing(callback: CallbackQuery, state: FSMContext) -> None:
    result = await cancel_flow(state)
    if callback.message:
        if result["status"] == "cancelled_manual":
            await callback.message.answer("Заявка отменена. Можно отправить новую заявку.")
        else:
            await callback.message.answer("Активная заявка для отмены не найдена.")
    await callback.answer("Отменено" if result["status"] == "cancelled_manual" else "Не найдена")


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
