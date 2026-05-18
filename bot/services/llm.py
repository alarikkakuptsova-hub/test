from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import date as _date
from typing import Any, Literal

import httpx

from bot.config import config
from bot.locks import stt_llm_queue
from bot.products.colors import normalize_color
from bot.products.registry import (
    PARAM_MAP,
    PRODUCT_AC_BOXES,
    PRODUCT_ALIASES,
    PRODUCT_BALCONIES,
    PRODUCT_FLEXIBLE_BORDERS,
    PRODUCT_REECHED_CEILINGS,
    PRODUCT_REECHED_FACADES,
    PRODUCT_SMOKE_PASSAGES,
    REQUIRED_PARAMS,
)

OLLAMA_MODEL = config.OLLAMA_MODEL
OLLAMA_TIMEOUT = config.OLLAMA_TIMEOUT_SECONDS
FALLBACK_RESULT = {
    "product_type": None,
    "params": {},
    "missing": [],
    "client_name": None,
    "client_phone": None,
    "object_name": None,
    "quantity": None,
    "delivery_date": None,
    "delivery_city": None,
}

BALCONY_LENGTH_THRESHOLD_MM = 4000

# Только эти два продукта имеют поле "материал" и только из этих материалов.
ALLOWED_MATERIALS = frozenset({"черный металл", "оцинкованный металл"})
PRODUCTS_WITH_MATERIAL = frozenset({PRODUCT_BALCONIES, PRODUCT_REECHED_FACADES})

PARAM_KEY_ALIASES = {
    "length": "длина",
    "height": "высота",
    "overall_height": "высота_общая",
    "width": "ширина",
    "depth": "глубина",
    "material": "материал",
    "color": "цвет",
    "type": "тип",
    "quantity": "количество",
    "profile_length": "рабочая_длина_профиля",
    "profile_height": "высота",
    "profile_thickness": "толщина_профиля",
    "coating": "тип_покрытия",
    "mounting_length": "длина_монтажной_части",
    "paving_space": "место_под_покрытие",
}

_ORDINAL_NUMBERS: dict[str, int] = {
    "первого": 1, "второго": 2, "третьего": 3, "четвертого": 4, "четвёртого": 4,
    "пятого": 5, "шестого": 6, "седьмого": 7, "восьмого": 8, "девятого": 9,
    "десятого": 10, "одиннадцатого": 11, "двенадцатого": 12, "тринадцатого": 13,
    "четырнадцатого": 14, "пятнадцатого": 15, "шестнадцатого": 16, "семнадцатого": 17,
    "восемнадцатого": 18, "девятнадцатого": 19, "двадцатого": 20,
    "двадцать первого": 21, "двадцать второго": 22, "двадцать третьего": 23,
    "двадцать четвертого": 24, "двадцать четвёртого": 24, "двадцать пятого": 25,
    "двадцать шестого": 26, "двадцать седьмого": 27, "двадцать восьмого": 28,
    "двадцать девятого": 29, "тридцатого": 30, "тридцать первого": 31,
}

_MONTH_NAMES: dict[str, int] = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}

DIMENSION_VALUE_PATTERN = (
    r"(\d+(?:[,.]\d+)?\s*"
    r"(?:мм|mm|см|cm|м|m|метр|метра|метров|сантиметр|сантиметра|сантиметров)?)"
)

PARAM_PATTERNS: dict[str, tuple[str, ...]] = {
    "длина": (rf"длина\s*[-–—:=]?\s*{DIMENSION_VALUE_PATTERN}", rf"\bдл\.?\s*{DIMENSION_VALUE_PATTERN}"),
    "высота": (rf"высота\s*[-–—:=]?\s*{DIMENSION_VALUE_PATTERN}", rf"\bвыс\.\s*{DIMENSION_VALUE_PATTERN}"),
    "ширина": (rf"ширина\s*[-–—:=]?\s*{DIMENSION_VALUE_PATTERN}", rf"\bшир\.\s*{DIMENSION_VALUE_PATTERN}"),
    "глубина": (rf"глубина\s*[-–—:=]?\s*{DIMENSION_VALUE_PATTERN}",),
    "цвет": (r"цвет\s*[:=]?\s*([^.,;\n]+)",),
    "тип": (r"тип\s*[:=]?\s*([^.,;\n]+)",),
    "материал": (r"материал\s*[:=]?\s*([^.,;\n]+)",),
    "цвет": (r"цвет\s*[:=]?\s*([^.,;\n]+)",),
    "рабочая_длина_профиля": (
        rf"(?:рабочая\s+длина\s+профиля|длина\s+профиля|профиль\s+длина)\s*[-–—:=]?\s*{DIMENSION_VALUE_PATTERN}",
    ),
    "длина_монтажной_части": (
        rf"(?:длина\s+монтажной\s+части|монтажная\s+часть)\s*[-–—:=]?\s*{DIMENSION_VALUE_PATTERN}",
    ),
    "место_под_покрытие": (
        rf"(?:место\s+под\s+покрытие|место\s+под\s+брусчатку|брусчатка)\s*[-–—:=]?\s*{DIMENSION_VALUE_PATTERN}",
    ),
    "толщина_профиля": (
        r"(?:толщина\s+профиля|толщина\s+до\s+сгиба|толщина)\s*[-–—:=]?\s*([0-9]+(?:[,.][0-9]+)?)",
    ),
    "тип_покрытия": (
        r"(?:тип\s+покрытия|покрытие)\s*[:=]?\s*([^.,;\n]+)",
    ),
}


ExtractionReason = Literal[
    "missing",
    "ambiguous",
    "invalid_format",
    "llm_only",
    "default_applied",
    "conflict",
]
FieldSource = Literal["regex", "llm", "user", "default"]


@dataclass(frozen=True)
class ExtractedField:
    value: Any | None
    source: FieldSource
    validated: bool
    reason: ExtractionReason | None = None


async def extract_params(text: str, product_type: str | None = None) -> dict[str, Any]:
    pre_fields = deterministic_extract(text, product_type)
    pre_result = _fields_to_result(pre_fields)
    pre_result["missing"] = _merge_missing_fields(pre_result)

    if _is_pre_result_complete(pre_result) or _should_skip_ollama(text, pre_result):
        pre_result["extracted_fields"] = pre_fields
        return pre_result

    async with stt_llm_queue.job():
        loop = asyncio.get_running_loop()
        try:
            response_text = await asyncio.wait_for(
                loop.run_in_executor(
                    None,
                    _call_ollama,
                    text,
                    pre_result["product_type"] or product_type,
                ),
                timeout=OLLAMA_TIMEOUT,
            )
        except (asyncio.TimeoutError, httpx.HTTPError, ValueError):
            pre_result["extracted_fields"] = pre_fields
            return pre_result

    llm_result = _parse_response(response_text, text)
    merged = _merge_results(pre_result, llm_result)
    merged["extracted_fields"] = _build_merged_fields(pre_fields, merged)
    return merged


def _call_ollama(text: str, product_type: str | None = None) -> str:
    prompt = _build_prompt(text, product_type)
    response = httpx.post(
        f"{config.OLLAMA_BASE_URL}/api/generate",
        json={
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"num_predict": 400},
            "keep_alive": -1,
        },
        timeout=float(OLLAMA_TIMEOUT),
    )
    response.raise_for_status()
    payload = response.json()
    return str(payload.get("response", ""))


def _build_prompt(text: str, product_type: str | None) -> str:
    product_hint = product_type or "auto-detect"
    catalog = _build_catalog_hint()
    known_hint = ""
    missing_hint = ""
    if product_type is not None:
        pre_result = _pre_extract_from_text(text, product_type)
        known = _known_values_for_prompt(pre_result)
        if known:
            known_hint = (
                "Детерминированный парсер уже нашёл эти значения. "
                "Не меняй их и не исправляй, используй как источник истины:\n"
                f"{json.dumps(known, ensure_ascii=False, sort_keys=True)}\n"
            )
        missing_hint = (
            "Заполняй через LLM только отсутствующие поля. "
            f"Сейчас отсутствуют: {', '.join(pre_result.get('missing') or []) or 'нет'}.\n"
        )
    return (
        "Ты извлекаешь структурированные параметры заказа из русскоязычных строительных заявок. "
        "Верни только JSON без пояснений и без markdown. "
        "JSON должен содержать ровно ключи: product_type, params, missing, client_name, client_phone, object_name, quantity, delivery_date, delivery_city. "
        f"Предпочтительный тип продукта: {product_hint}. "
        "Если продукт не распознан, верни product_type = null. "
        "Каталог продуктов и допустимые русские ключи params:\n"
        f"{catalog}\n"
        f"{known_hint}"
        f"{missing_hint}"
        "ВАЖНО: все ключи внутри params должны быть ТОЛЬКО на русском языке и только из каталога выше. "
        "Нельзя использовать английские ключи вроде length, width, height, material, quantity.\n"
        "Если в тексте заявки встречается точное название продукта из каталога, скопируй его в product_type без изменений.\n"
        "Не придумывай близкий по смыслу продукт и не заменяй один продукт на другой.\n"
        "object_name = название объекта, ЖК, стройки или проекта (например, 'ЖК Семейный').\n"
        "Если есть слова 'объект', 'ЖК', 'стройка', 'проект', обычно следующее название и есть object_name.\n"
        "Если есть шаблон 'Объект: ...', возьми значение после двоеточия как object_name.\n"
        "quantity = количество изделий, секций или единиц заказа. quantity не является размером в мм, см или м. "
        "Если в тексте есть 'длина 2000' или 'высота 1200', это размеры, а не quantity.\n"
        "Если есть слова 'количество', 'штук', 'шт', 'изделий', 'изделия', 'изделие', 'секций', число рядом с ними обычно и есть quantity.\n"
        "delivery_date = желаемая дата поставки на объект в формате ДД.ММ.ГГГГ.\n"
        "Если есть шаблон 'Дата поставки: ...', 'Желаемая дата поставки: ...' или 'Срок поставки: ...', возьми дату как delivery_date.\n"
        "delivery_city = город поставки. Если есть шаблон 'Город: ...', 'Город поставки: ...' или 'г. ...', возьми город как delivery_city.\n"
        "client_name = имя клиента, компании или заказчика. Если есть слова 'клиент', 'заказчик', 'контрагент', "
        "название рядом с ними обычно и есть client_name.\n"
        "Если есть шаблон 'Клиент: ...' или 'Заказчик: ...', возьми значение после двоеточия как client_name.\n"
        "Если после 'Клиент:' или 'Заказчик:' стоит название компании с префиксом 'ООО', 'ИП', 'АО' или похожим, "
        "сохрани всю фразу до следующей точки как client_name.\n"
        "client_phone = телефон клиента как строка, без преобразования в число, если телефон указан в заявке.\n"
        "Для продуктов с полем 'материал' нормализуй значения так:\n"
        "- 'оцинковка'/'цинк'/'оцинкованный' -> 'оцинкованный металл'\n"
        "- 'черный'/'чм'/'черный металл'/'чёрный' -> 'черный металл'\n"
        "Если материал назван клиентом иначе, всё равно извлеки его как сказал клиент.\n"
        f"Для продукта '{PRODUCT_BALCONIES}' используй как обязательный параметр только 'длина'. "
        "Высота общая и цвет по умолчанию задаются менеджером позже и не должны попадать в missing, если они не указаны.\n"
        "Если client_name, object_name, quantity, delivery_date, delivery_city или обязательные product params отсутствуют, "
        "добавь имена недостающих полей в missing.\n"
        "Пример:\n"
        "Запрос: 'Нужны балконные ограждения для ЖК Семейный, длина 2000, "
        "заказчик ООО Ромашка, телефон +79991234567, 5 штук, дата поставки 20.05.2026.'\n"
        "Ответ:\n"
        "{"
        f"\"product_type\":\"{PRODUCT_BALCONIES}\","
        "\"params\":{\"длина\":\"2000\"},"
        "\"missing\":[],"
        "\"client_name\":\"ООО Ромашка\","
        "\"client_phone\":\"+79991234567\","
        "\"object_name\":\"ЖК Семейный\","
        "\"quantity\":5,"
        "\"delivery_date\":\"20.05.2026\","
        "\"delivery_city\":\"Хабаровск\""
        "}\n"
        "Пример 2:\n"
        f"Запрос: 'Тип продукта: {PRODUCT_BALCONIES}. Объект: ЖК Тест. Клиент: ООО Тест. "
        "Телефон: 79991234567. Количество: 5. Длина: 2000. Желаемая дата поставки: 25.05.2026. Город поставки: Владивосток.'\n"
        "Ответ:\n"
        "{"
        f"\"product_type\":\"{PRODUCT_BALCONIES}\","
        "\"params\":{\"длина\":\"2000\"},"
        "\"missing\":[],"
        "\"client_name\":\"ООО Тест\","
        "\"client_phone\":\"79991234567\","
        "\"object_name\":\"ЖК Тест\","
        "\"quantity\":5,"
        "\"delivery_date\":\"25.05.2026\","
        "\"delivery_city\":\"Владивосток\""
        "}\n"
        f"Запрос: {text}"
    )


def _build_catalog_hint() -> str:
    lines = []
    for product_name, params in REQUIRED_PARAMS.items():
        lines.append(f"- {product_name} (params: {', '.join(params)})")
    return "\n".join(lines)


def _known_values_for_prompt(result: dict[str, Any]) -> dict[str, Any]:
    known: dict[str, Any] = {}
    for key in ("product_type", "client_name", "client_phone", "object_name", "quantity", "delivery_date", "delivery_city"):
        value = result.get(key)
        if value not in (None, "", {}):
            known[key] = value
    params = {key: value for key, value in (result.get("params") or {}).items() if value not in (None, "")}
    if params:
        known["params"] = params
    return known


def _pre_extract_from_text(text: str, product_type: str | None = None) -> dict[str, Any]:
    fields = deterministic_extract(text, product_type)
    result = _fields_to_result(fields)
    result["missing"] = _merge_missing_fields(result)
    return result


def deterministic_extract(text: str, product_type: str | None = None) -> dict[str, ExtractedField]:
    resolved_product = _resolve_product_type(text, product_type)
    fields: dict[str, ExtractedField] = {
        "product_type": _regex_field(resolved_product),
        "client_name": _regex_field(_extract_client_name(text)),
        "client_phone": _regex_field(_extract_phone(text)),
        "object_name": _regex_field(_extract_object_name(text)),
        "quantity": _regex_field(_extract_quantity(text)),
        "delivery_date": _regex_field(_extract_delivery_date(text)),
        "delivery_city": _regex_field(_extract_delivery_city(text)),
    }
    for param_name, value in _extract_params_from_text(text, resolved_product).items():
        fields[f"params.{param_name}"] = _regex_field(value)
    return _validate_extracted_fields(fields)


def _fields_to_result(fields: dict[str, ExtractedField]) -> dict[str, Any]:
    result = FALLBACK_RESULT.copy()
    params: dict[str, Any] = {}
    for field_name, field in fields.items():
        if field_name.startswith("params."):
            param_name = field_name.split(".", 1)[1]
            if field.value is not None:
                params[param_name] = field.value
        elif field_name in result:
            result[field_name] = field.value
    result["params"] = params
    return result


def _regex_field(value: Any | None) -> ExtractedField:
    if value in (None, ""):
        return ExtractedField(value=None, source="regex", validated=False, reason="missing")
    return ExtractedField(value=value, source="regex", validated=True)


def _validate_extracted_fields(fields: dict[str, ExtractedField]) -> dict[str, ExtractedField]:
    validated = dict(fields)
    delivery_date = validated.get("delivery_date")
    if delivery_date is not None and delivery_date.value:
        if _parse_date_value(str(delivery_date.value)) is None:
            validated["delivery_date"] = ExtractedField(
                value=delivery_date.value,
                source=delivery_date.source,
                validated=False,
                reason="invalid_format",
            )
    return validated


def _extract_params_from_text(text: str, product_type: str | None) -> dict[str, Any]:
    candidate_keys = REQUIRED_PARAMS.get(product_type, [])
    params: dict[str, Any] = {}

    if product_type == PRODUCT_AC_BOXES:
        params.update(_extract_ac_box_params_from_text(text))
    if product_type == PRODUCT_FLEXIBLE_BORDERS:
        params.update(_extract_flexible_bordure_params_from_text(text))

    for key in candidate_keys:
        if key in params:
            continue
        for pattern in PARAM_PATTERNS.get(key, ()):
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                params[key] = match.group(1).strip(" \"'")
                break

    if tuple(candidate_keys) == ("длина",) and "длина" not in params:
        length = _extract_single_dimension_value(text)
        if length is not None:
            params["длина"] = length

    if product_type in {PRODUCT_BALCONIES, PRODUCT_SMOKE_PASSAGES}:
        params.update(_extract_balcony_optional_params_from_text(text))

    if "цвет" in params:
        params["цвет"] = normalize_color(str(params["цвет"])) or params["цвет"]

    if "материал" in candidate_keys and "материал" not in params:
        lowered = text.casefold()
        if "оцинков" in lowered or "цинк" in lowered:
            params["материал"] = "оцинкованный металл"
        elif "чёрн" in lowered or "черн" in lowered or "чм" in lowered:
            params["материал"] = "черный металл"

    return params


def _extract_flexible_bordure_params_from_text(text: str) -> dict[str, Any]:
    params: dict[str, Any] = {}
    lowered = text.casefold().replace("ё", "е")
    if re.search(r"\b[тt]\s*[- ]?\s*бордюр", lowered) or "под брусчатку" in lowered:
        params["тип_бордюра"] = "t_bordure"
    elif re.search(r"\b(?:l|л)\s*[- ]?\s*бордюр", lowered):
        params["тип_бордюра"] = "l_bordure"

    for key in ("рабочая_длина_профиля", "толщина_профиля"):
        for pattern in PARAM_PATTERNS.get(key, ()):
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                params[key] = match.group(1).strip(" \"'")
                break
    return params


def _extract_balcony_optional_params_from_text(text: str) -> dict[str, Any]:
    params: dict[str, Any] = {}
    height = _extract_dimension_by_labels(
        text,
        (
            "высота общая",
            "общая высота",
            "высота ограждения",
            "высота",
            "выс.",
        ),
    )
    color = _extract_color_from_text(text) if re.search(r"\bцвет\b", text, re.IGNORECASE) else None
    if height:
        params["высота_общая"] = height
    if color:
        params["цвет"] = color
    return params


def _extract_ac_box_params_from_text(text: str) -> dict[str, Any]:
    positions = _extract_ac_box_positions_from_text(text)
    if len(positions) > 1:
        return {"positions": positions}
    return _extract_ac_box_single_params(text)


def _extract_ac_box_single_params(text: str) -> dict[str, Any]:
    params: dict[str, Any] = {}
    width = _extract_dimension_by_labels(text, ("ширина", "шир."))
    height = _extract_dimension_by_labels(text, ("высота", "выс."))
    depth = _extract_dimension_by_labels(
        text,
        ("глубина", "вынос", "отступ", "расстояние от стены"),
    )
    color = _extract_color_from_text(text)
    facade = _extract_facade_thickness_from_text(text)
    cassette_thickness = _extract_cassette_thickness_from_text(text)
    variant = _extract_ac_box_variant(text)
    triplet = _extract_dimension_triplet(text)
    if triplet:
        width = width or triplet[0]
        height = height or triplet[1]
        depth = depth or triplet[2]
        if not all((
            _extract_dimension_by_labels(text, ("ширина", "шир.")),
            _extract_dimension_by_labels(text, ("высота", "выс.")),
            _extract_dimension_by_labels(
                text,
                ("глубина", "вынос", "отступ", "расстояние от стены"),
            ),
        )):
            params["_dimensions_order_unconfirmed"] = "×".join(triplet)
    if width:
        params["ширина"] = width
    if height:
        params["высота"] = height
    if depth:
        params["глубина"] = depth
    if color:
        params["цвет"] = color
    if facade:
        params["толщина_фасада"] = facade
    if cassette_thickness:
        params["толщина_кассеты"] = cassette_thickness
    if variant:
        params["тип_короба"] = variant
    return params


def _extract_ac_box_positions_from_text(text: str) -> list[dict[str, Any]]:
    matches = list(re.finditer(r"(?:короб|позиция)\s*(\d+)", text, re.IGNORECASE))
    if not matches:
        return []
    common_variant = _extract_ac_box_variant(text)
    common_facade = _extract_facade_thickness_from_text(text)
    common_cassette = _extract_cassette_thickness_from_text(text)
    positions: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        segment = text[start:end]
        params = _extract_ac_box_single_params(segment)
        quantity = _extract_quantity(segment)
        if quantity is not None:
            params["quantity"] = str(quantity)
        if common_variant and "тип_короба" not in params:
            params["тип_короба"] = common_variant
        if common_facade and "толщина_фасада" not in params:
            params["толщина_фасада"] = common_facade
        if common_cassette and "толщина_кассеты" not in params:
            params["толщина_кассеты"] = common_cassette
        mapped = _ac_box_position_mapping_from_params(params)
        if mapped is not None:
            positions.append(mapped)
    return positions


def _ac_box_position_mapping_from_params(params: dict[str, Any]) -> dict[str, Any] | None:
    required = ("ширина", "высота", "глубина", "цвет", "quantity")
    if not all(params.get(key) for key in required):
        return None
    result: dict[str, Any] = {
        "width": str(params["ширина"]),
        "height": str(params["высота"]),
        "depth": str(params["глубина"]),
        "color": normalize_color(str(params["цвет"])) or str(params["цвет"]),
        "quantity": str(params["quantity"]),
        "variant": params.get("тип_короба") or "with_extension",
    }
    if params.get("толщина_фасада"):
        result["facade_thickness"] = str(params["толщина_фасада"])
    if params.get("толщина_кассеты"):
        result["cassette_thickness"] = str(params["толщина_кассеты"]).replace(",", ".")
    return result


def _extract_facade_thickness_from_text(text: str) -> str | None:
    labeled = _extract_dimension_by_labels(
        text,
        (
            "толщина фасада",
            "фасад",
            "утеплитель + вент зазор",
            "утеплитель и вент зазор",
            "утеплитель плюс вент зазор",
            "вент зазор",
            "вентзазор",
        ),
    )
    if labeled:
        return labeled
    lowered = text.casefold()
    if "утепл" in lowered and ("вент" in lowered or "зазор" in lowered):
        match = re.search(r"\b([0-9]{2,5})\b", text)
        if match:
            return match.group(1)
    return None


def _extract_cassette_thickness_from_text(text: str) -> str | None:
    patterns = (
        r"(?:толщина\s+кассеты|кассета|металл)\s*[:=]?\s*([0-9]+(?:[,.][0-9]+)?)",
        r"([0-9]+(?:[,.][0-9]+)?)\s*мм\s*(?:кассета|металл)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1).replace(",", ".")
    return None


def _extract_dimension_by_labels(text: str, labels: tuple[str, ...]) -> str | None:
    for label in labels:
        pattern = rf"{re.escape(label)}\s*[-–—:=]?\s*([0-9]{{2,5}}|[а-яё\s-]{{3,40}})"
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            continue
        raw = match.group(1).strip(" .,;")
        parsed = _parse_number_like(raw)
        if parsed is not None:
            return str(parsed)
    return None


def _extract_dimension_triplet(text: str) -> tuple[str, str, str] | None:
    match = re.search(
        r"\b([0-9]{2,5})\s*(?:x|х|\*|×)\s*([0-9]{2,5})\s*(?:x|х|\*|×)\s*([0-9]{2,5})\b",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    return match.group(1), match.group(2), match.group(3)


def _extract_single_dimension_value(text: str) -> str | None:
    without_noise = re.sub(r"\+?\d[\d\-\s\(\)]{8,}\d", " ", text)
    without_noise = re.sub(r"\b\d{2}\.\d{2}\.\d{4}\b", " ", without_noise)
    candidates: list[str] = []
    for match in re.finditer(
        r"\b(\d+(?:[,.]\d+)?)\s*(мм|mm|см|cm|м|m|метр|метра|метров|сантиметр|сантиметра|сантиметров)?\b",
        without_noise,
        re.IGNORECASE,
    ):
        raw_number, unit = match.group(1), match.group(2) or ""
        try:
            numeric = float(raw_number.replace(",", "."))
        except ValueError:
            continue
        if not unit and numeric < 100:
            continue
        value = f"{raw_number}{unit}" if unit else raw_number
        candidates.append(value)
    unique = list(dict.fromkeys(candidates))
    if len(unique) == 1:
        return unique[0]
    return None


def _extract_color_from_text(text: str) -> str | None:
    labeled = re.search(r"цвет\s*[:=]?\s*([^.,;\n]+)", text, re.IGNORECASE)
    if labeled:
        raw = labeled.group(1).strip(" \"'")
        raw = re.split(r"\s+\d+\s*(?:штук|шт)\b", raw, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        return normalize_color(raw) or raw
    for color_name in ("графит", "белый", "белых", "шоколад", "черный", "чёрный"):
        if re.search(rf"\b{color_name}\b", text, re.IGNORECASE):
            normalized = normalize_color(color_name.rstrip("х"))
            return normalized or color_name
    return None


def _extract_ac_box_variant(text: str) -> str | None:
    lowered = text.casefold()
    if "без удлин" in lowered:
        return "without_extension"
    if "с удлин" in lowered:
        return "with_extension"
    return None


def _parse_number_like(value: str) -> int | None:
    digits = re.search(r"\d{1,5}", value)
    if digits:
        return int(digits.group(0))
    words = value.casefold().replace("ё", "е")
    units = {
        "ноль": 0,
        "один": 1,
        "одна": 1,
        "два": 2,
        "две": 2,
        "три": 3,
        "четыре": 4,
        "пять": 5,
        "шесть": 6,
        "семь": 7,
        "восемь": 8,
        "девять": 9,
    }
    teens = {
        "десять": 10,
        "одиннадцать": 11,
        "двенадцать": 12,
        "тринадцать": 13,
        "четырнадцать": 14,
        "пятнадцать": 15,
        "шестнадцать": 16,
        "семнадцать": 17,
        "восемнадцать": 18,
        "девятнадцать": 19,
    }
    tens = {
        "двадцать": 20,
        "тридцать": 30,
        "сорок": 40,
        "пятьдесят": 50,
        "шестьдесят": 60,
        "семьдесят": 70,
        "восемьдесят": 80,
        "девяносто": 90,
    }
    hundreds = {
        "сто": 100,
        "двести": 200,
        "триста": 300,
        "четыреста": 400,
        "пятьсот": 500,
        "шестьсот": 600,
        "семьсот": 700,
        "восемьсот": 800,
        "девятьсот": 900,
    }
    total = 0
    matched = False
    for word in re.findall(r"[а-яё]+", words):
        if word in hundreds:
            total += hundreds[word]
            matched = True
        elif word in tens:
            total += tens[word]
            matched = True
        elif word in teens:
            total += teens[word]
            matched = True
        elif word in units:
            total += units[word]
            matched = True
    return total if matched else None


def _is_pre_result_complete(result: dict[str, Any]) -> bool:
    return (
        result.get("product_type") in REQUIRED_PARAMS
        and not result.get("missing")
        and bool(result.get("client_name"))
        and bool(result.get("object_name"))
        and bool(result.get("quantity"))
        and bool(result.get("delivery_date"))
        and bool(result.get("delivery_city"))
    )


def _should_skip_ollama(source_text: str, pre_result: dict[str, Any]) -> bool:
    if pre_result.get("product_type") not in REQUIRED_PARAMS:
        return False
    params = pre_result.get("params") or {}
    required = REQUIRED_PARAMS.get(pre_result.get("product_type"), [])
    if all(params.get(name) for name in required) or (
        pre_result.get("product_type") == PRODUCT_AC_BOXES and params.get("positions")
    ):
        return True
    if pre_result.get("product_type") == PRODUCT_AC_BOXES and all(
        params.get(name) for name in ("ширина", "высота", "глубина")
    ):
        return True

    labeled_markers = (
        "тип продукта:",
        "объект:",
        "клиент:",
        "телефон:",
        "количество:",
        "длина:",
        "ширина:",
        "высота:",
        "материал:",
        "цвет:",
        "дата поставки:",
        "желаемая дата поставки:",
        "город:",
        "город поставки:",
    )
    normalized = source_text.casefold()
    return any(marker in normalized for marker in labeled_markers)


def _merge_results(pre_result: dict[str, Any], llm_result: dict[str, Any]) -> dict[str, Any]:
    merged = FALLBACK_RESULT.copy()
    merged.update(llm_result)

    if pre_result.get("product_type"):
        merged["product_type"] = pre_result["product_type"]
    if pre_result.get("client_name"):
        merged["client_name"] = pre_result["client_name"]
    if pre_result.get("client_phone"):
        merged["client_phone"] = pre_result["client_phone"]
    if pre_result.get("object_name"):
        merged["object_name"] = pre_result["object_name"]
    if pre_result.get("quantity"):
        merged["quantity"] = pre_result["quantity"]
    if pre_result.get("delivery_date"):
        merged["delivery_date"] = pre_result["delivery_date"]
    if pre_result.get("delivery_city"):
        merged["delivery_city"] = pre_result["delivery_city"]

    params = dict(merged.get("params") or {})
    params.update(pre_result.get("params") or {})
    merged["params"] = params
    merged["missing"] = _merge_missing_fields(merged)
    return merged


def _build_merged_fields(
    pre_fields: dict[str, ExtractedField],
    merged: dict[str, Any],
) -> dict[str, ExtractedField]:
    final: dict[str, ExtractedField] = dict(pre_fields)
    top_level = ("client_name", "client_phone", "object_name", "quantity", "delivery_date", "delivery_city")
    for field_name in top_level:
        pre_field = pre_fields.get(field_name)
        merged_value = merged.get(field_name)
        if merged_value and (pre_field is None or pre_field.value is None):
            final[field_name] = ExtractedField(value=merged_value, source="llm", validated=True)
    return _validate_extracted_fields(final)


def is_material_supported(product_type: str | None, params: dict) -> bool:
    if product_type not in PRODUCTS_WITH_MATERIAL:
        return True
    material = params.get("материал", "").strip().lower()
    if not material:
        return True
    return material in ALLOWED_MATERIALS


def _parse_response(raw_text: str, source_text: str = "") -> dict[str, Any]:
    cleaned = _strip_json_fence(raw_text)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        return FALLBACK_RESULT.copy()

    result = FALLBACK_RESULT.copy()
    result["product_type"] = payload.get("product_type")
    result["params"] = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    result["client_name"] = payload.get("client_name")
    result["client_phone"] = _normalize_phone(payload.get("client_phone"))
    result["object_name"] = payload.get("object_name") or None
    result["quantity"] = payload.get("quantity") or None
    result["delivery_date"] = payload.get("delivery_date") or None
    result["delivery_city"] = payload.get("delivery_city") or None

    missing = payload.get("missing")
    if isinstance(missing, list):
        result["missing"] = [item for item in missing if isinstance(item, str)]
    else:
        result["missing"] = _infer_missing(result["product_type"], result["params"])

    return _post_process_result(result, source_text)


def _post_process_result(result: dict[str, Any], source_text: str) -> dict[str, Any]:
    normalized = FALLBACK_RESULT.copy()
    normalized.update(result)

    normalized["params"] = _normalize_param_keys(normalized.get("params") or {})
    normalized["product_type"] = _resolve_product_type(source_text, normalized.get("product_type"))

    if not normalized.get("client_phone"):
        normalized["client_phone"] = _extract_phone(source_text)
    if not normalized.get("client_name"):
        normalized["client_name"] = _extract_client_name(source_text)
    if not normalized.get("object_name"):
        normalized["object_name"] = _extract_object_name(source_text)
    if not normalized.get("quantity"):
        normalized["quantity"] = _extract_quantity(source_text)
    if not normalized.get("delivery_date"):
        normalized["delivery_date"] = _extract_delivery_date(source_text)
    if not normalized.get("delivery_city"):
        normalized["delivery_city"] = _extract_delivery_city(source_text)

    normalized["missing"] = _merge_missing_fields(normalized)
    return normalized


def _normalize_param_keys(params: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key, value in params.items():
        if not isinstance(key, str):
            continue
        mapped_key = PARAM_KEY_ALIASES.get(key.strip().lower(), key)
        normalized[mapped_key] = value
    return normalized


def _resolve_product_type(source_text: str, current_product_type: Any) -> str | None:
    normalized_text = _normalize_text(source_text)
    if isinstance(current_product_type, str) and current_product_type in PARAM_MAP:
        return current_product_type
    if any(alias in normalized_text for alias in (
        "короба под кондиционеры",
        "короб под кондиционер",
        "короб для кондиционера",
        "короба кондиционеров",
        "короба для кондиционеров",
    )):
        return PRODUCT_AC_BOXES

    normalized_current = _normalize_text(current_product_type) if isinstance(current_product_type, str) else ""
    matches: list[tuple[int, str]] = []
    for product_name, aliases in PRODUCT_ALIASES.items():
        for alias in aliases:
            if alias in normalized_text or normalized_current == alias:
                matches.append((len(alias), product_name))
    if matches:
        return max(matches, key=lambda item: item[0])[1]
    return current_product_type if isinstance(current_product_type, str) else None


def _parse_russian_word_date(text: str) -> str | None:
    ordinals_sorted = sorted(_ORDINAL_NUMBERS, key=len, reverse=True)
    ordinal_pat = "|".join(re.escape(o) for o in ordinals_sorted)
    month_pat = "|".join(re.escape(m) for m in _MONTH_NAMES)
    pattern = rf"\b({ordinal_pat}|\d{{1,2}})\s+({month_pat})(?:\s+(\d{{4}}))?"
    match = re.search(pattern, text.lower())
    if not match:
        return None

    day_raw, month_raw, year_raw = match.group(1), match.group(2), match.group(3)
    day = _ORDINAL_NUMBERS.get(day_raw) or (int(day_raw) if day_raw.isdigit() else None)
    month = _MONTH_NAMES.get(month_raw)
    if day is None or month is None or not (1 <= day <= 31):
        return None

    today = _date.today()
    year = int(year_raw) if year_raw else today.year
    try:
        candidate = _date(year, month, day)
    except ValueError:
        return None
    if not year_raw and candidate < today:
        year += 1
        try:
            candidate = _date(year, month, day)
        except ValueError:
            return None
    return candidate.strftime("%d.%m.%Y")


def _parse_date_value(value: str) -> _date | None:
    match = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", value.strip())
    if not match:
        return None
    day, month, year = (int(part) for part in match.groups())
    try:
        return _date(year, month, day)
    except ValueError:
        return None


def _extract_client_name(source_text: str) -> str | None:
    labeled = _extract_labeled_value(source_text, ("клиент", "заказчик", "контрагент"))
    if labeled:
        return _normalize_client_name(labeled)

    no_colon = re.search(
        r"(?i:клиент|заказчик|контрагент)\s+([А-ЯЁ][А-Яа-яЁё\-]+(?:\s+[А-ЯЁ][А-Яа-яЁё\-]+){0,2})",
        source_text,
    )
    if no_colon:
        return no_colon.group(1).strip()

    company = re.search(r"\b(ООО|ИП|АО)\s+[^.,;\n]+", source_text, re.IGNORECASE)
    if company:
        return _normalize_client_name(company.group(0))
    return None


def _normalize_client_name(value: str) -> str:
    cleaned = value.strip(" \"'")
    for prefix in ("ооо", "ип", "ао"):
        if cleaned.casefold().startswith(prefix + " "):
            return prefix.upper() + cleaned[len(prefix):]
    return cleaned


def _extract_labeled_value(source_text: str, labels: tuple[str, ...]) -> str | None:
    for label in labels:
        match = re.search(
            rf"(?:^|[.;\n])\s*(?:[-*•]\s*)?{label}\s*(?::|=|-|–|—)?\s*([^;\n]+)",
            source_text,
            re.IGNORECASE,
        )
        if match:
            value = match.group(1).strip(" \"'")
            # Stop before the next field label (". Любой заголовок:") so "ул. Тестовая 1. Количество: 5" → "ул. Тестовая 1"
            value = re.split(r"\.\s+[^\n.:]{2,}:", value)[0]
            value = value.strip(" .,;\"'")
            if value:
                return value
    return None


def _extract_object_name(source_text: str) -> str | None:
    labeled = _extract_labeled_value(source_text, ("объект",))
    if labeled:
        return _normalize_object_name(labeled)

    match = re.search(r"\b(?:жк|жилой\s+комплекс|дом)\s+([A-Za-zА-Яа-яЁё0-9\- ]+)", source_text, re.IGNORECASE)
    if match:
        name = match.group(1).strip(" .,;")
        prefix = match.group(0)[: match.group(0).lower().find(name.lower())].strip()
        return _normalize_object_name(f"{prefix} {name}")
    return None


def _normalize_object_name(value: str) -> str:
    cleaned = value.strip(" .,;\"'")
    if not cleaned:
        return cleaned
    match = re.match(r"(?i)^(жк|жилой\s+комплекс|дом)\s+(.+)$", cleaned)
    if not match:
        return cleaned
    prefix = match.group(1).casefold()
    name = match.group(2).strip(" .,;\"'")
    if prefix == "жк":
        return f"ЖК {name}"
    if prefix == "дом":
        return f"Дом {name}"
    return f"Жилой комплекс {name}"


def normalize_length_to_mm(value: str) -> int | None:
    """Convert length string to mm. Values < 100 treated as meters, >= 100 as mm."""
    cleaned = value.strip().casefold().replace(",", ".")
    match = re.search(r"(\d+(?:\.\d+)?)\s*([a-zа-я]*)", cleaned)
    if not match:
        return None
    try:
        num = float(match.group(1))
    except ValueError:
        return None
    if num <= 0:
        return None
    unit = match.group(2)
    if unit in {"м", "m", "метр", "метра", "метров"}:
        return round(num * 1000)
    if unit in {"см", "cm", "сантиметр", "сантиметра", "сантиметров"}:
        return round(num * 10)
    if num < 100:
        return round(num * 1000)
    return round(num)


def resolve_balcony_product_by_length(length_mm: int) -> str:
    """Return correct product type based on length."""
    if length_mm > BALCONY_LENGTH_THRESHOLD_MM:
        return PRODUCT_SMOKE_PASSAGES
    return PRODUCT_BALCONIES


def _normalize_phone(value: Any) -> str | None:
    if not value or not isinstance(value, str):
        return None
    digits = re.sub(r"[^\d+]", "", value)
    if len(digits) < 7:
        return None
    return digits


def _extract_phone(source_text: str) -> str | None:
    labeled = re.search(r"(?:телефон|phone)\s*:\s*(\+?\d[\d\- \t\(\)]{8,}\d)", source_text, re.IGNORECASE)
    if labeled:
        return re.sub(r"[^\d+]", "", labeled.group(1))

    match = re.search(r"(\+?\d[\d\- \t\(\)]{8,}\d)", source_text)
    if not match:
        return None
    return re.sub(r"[^\d+]", "", match.group(1))


def _extract_quantity(source_text: str) -> int | None:
    labeled = re.search(r"(?:количество)\s*:\s*(\d+)", source_text, re.IGNORECASE)
    if labeled:
        return int(labeled.group(1))

    with_units = re.search(
        r"(\d+)\s*(?:штук|шт|изделий|изделия|изделие|секций|единиц)",
        source_text,
        re.IGNORECASE,
    )
    if with_units:
        return int(with_units.group(1))
    words_quantity = re.search(
        r"([а-яё\s-]{3,40})\s*(?:штук|шт|изделий|изделия|изделие|секций|единиц)",
        source_text,
        re.IGNORECASE,
    )
    if words_quantity:
        parsed = _parse_number_like(words_quantity.group(1))
        if parsed is not None:
            return parsed
    return None


def _extract_delivery_date(source_text: str) -> str | None:
    bare = re.search(r"\b(\d{2}\.\d{2}\.\d{4})\b", source_text)
    if bare:
        return bare.group(1)

    labeled = re.search(
        r"(?:дата\s+поставки|поставка|срок\s+поставки)\s*:\s*(\d{2}\.\d{2}\.\d{4})",
        source_text,
        re.IGNORECASE,
    )
    if labeled:
        return labeled.group(1)

    inline = re.search(
        r"(?:дата\s+поставки|поставка|срок\s+поставки)[^0-9]*(\d{2}\.\d{2}\.\d{4})",
        source_text,
        re.IGNORECASE,
    )
    if inline:
        return inline.group(1)
    return _parse_russian_word_date(source_text)


def _extract_delivery_city(source_text: str) -> str | None:
    labeled = _extract_labeled_value(source_text, ("город поставки", "город"))
    if labeled:
        value = re.sub(r"^(?:поставки|доставки)\s+", "", labeled, flags=re.IGNORECASE)
        return _normalize_delivery_city(value)

    inline_city = re.search(
        r"(?:^|[.,;\n])\s*(?:город(?:\s+поставки)?|г\.)\s+([A-Za-zА-Яа-яЁё\- ]+)",
        source_text,
        re.IGNORECASE,
    )
    if inline_city:
        return _normalize_delivery_city(inline_city.group(1))

    inline = re.search(r"\bг\.\s*([A-Za-zА-Яа-яЁё\- ]+)", source_text)
    if inline:
        return _normalize_delivery_city(inline.group(1))
    contextual = _extract_contextual_delivery_city(source_text)
    if contextual:
        return contextual
    standalone = _extract_standalone_delivery_city(source_text)
    if standalone:
        return standalone
    return _known_delivery_city_in_text(source_text)


KNOWN_DELIVERY_CITIES = {
    # Приморский край
    "артем": "Артём",
    "артема": "Артём",
    "артёма": "Артём",
    "артём": "Артём",
    "владивосток": "Владивосток",
    "владивостока": "Владивосток",
    "владивостоке": "Владивосток",
    "владивостоку": "Владивосток",
    "находка": "Находка",
    "находки": "Находка",
    "находке": "Находка",
    "находку": "Находка",
    "уссурийск": "Уссурийск",
    "уссурийска": "Уссурийск",
    "уссурийске": "Уссурийск",
    # Хабаровский край
    "хабаровск": "Хабаровск",
    "хабаровска": "Хабаровск",
    "хабаровске": "Хабаровск",
    "хабаровску": "Хабаровск",
    "комсомольск": "Комсомольск-на-Амуре",
    "комсомольска": "Комсомольск-на-Амуре",
    "комсомольске": "Комсомольск-на-Амуре",
    "комсомольск-на-амуре": "Комсомольск-на-Амуре",
    # Иркутская область
    "иркутск": "Иркутск",
    "иркутска": "Иркутск",
    "иркутске": "Иркутск",
    "иркутску": "Иркутск",
    "ангарск": "Ангарск",
    "ангарска": "Ангарск",
    # Другие регионы ДФО
    "якутск": "Якутск",
    "якутска": "Якутск",
    "якутске": "Якутск",
    "благовещенск": "Благовещенск",
    "благовещенска": "Благовещенск",
    "благовещенске": "Благовещенск",
    "южно-сахалинск": "Южно-Сахалинск",
    "южно-сахалинска": "Южно-Сахалинск",
    "южно-сахалинске": "Южно-Сахалинск",
    "магадан": "Магадан",
    "магадана": "Магадан",
    "магадане": "Магадан",
    "петропавловск-камчатский": "Петропавловск-Камчатский",
    "петропавловске-камчатском": "Петропавловск-Камчатский",
    "петропавловск": "Петропавловск-Камчатский",
    "биробиджан": "Биробиджан",
    "чита": "Чита",
    "читы": "Чита",
    "чите": "Чита",
    # Москва и Подмосковье
    "москва": "Москва",
    "москвы": "Москва",
    "москве": "Москва",
    "москву": "Москва",
    "московская область": "Москва",
    "мо": "Москва",
    "сергиев посад": "Сергиев Посад",
    "сергиева посада": "Сергиев Посад",
    "сергиевом посаде": "Сергиев Посад",
    "сергиев посаде": "Сергиев Посад",
    # Санкт-Петербург
    "санкт-петербург": "Санкт-Петербург",
    "санкт-петербурга": "Санкт-Петербург",
    "санкт-петербурге": "Санкт-Петербург",
    "петербург": "Санкт-Петербург",
    "петербурга": "Санкт-Петербург",
    "петербурге": "Санкт-Петербург",
    "питер": "Санкт-Петербург",
    "питера": "Санкт-Петербург",
    "питере": "Санкт-Петербург",
    "спб": "Санкт-Петербург",
    # Сибирь
    "новосибирск": "Новосибирск",
    "новосибирска": "Новосибирск",
    "новосибирске": "Новосибирск",
    "новосибирску": "Новосибирск",
    "екатеринбург": "Екатеринбург",
    "екатеринбурга": "Екатеринбург",
    "екатеринбурге": "Екатеринбург",
    "красноярск": "Красноярск",
    "красноярска": "Красноярск",
    "красноярске": "Красноярск",
    "омск": "Омск",
    "омска": "Омск",
    "омске": "Омск",
    "тюмень": "Тюмень",
    "тюмени": "Тюмень",
    "томск": "Томск",
    "томска": "Томск",
    "томске": "Томск",
    "пермь": "Пермь",
    "перми": "Пермь",
    "барнаул": "Барнаул",
    "барнаула": "Барнаул",
    "барнауле": "Барнаул",
    "кемерово": "Кемерово",
    "кемерова": "Кемерово",
    "кемерове": "Кемерово",
    "новокузнецк": "Новокузнецк",
    # Поволжье
    "казань": "Казань",
    "казани": "Казань",
    "нижний новгород": "Нижний Новгород",
    "нижнего новгорода": "Нижний Новгород",
    "нижнем новгороде": "Нижний Новгород",
    "нижний": "Нижний Новгород",
    "самара": "Самара",
    "самары": "Самара",
    "самаре": "Самара",
    "самару": "Самара",
    "уфа": "Уфа",
    "уфы": "Уфа",
    "уфе": "Уфа",
    "уфу": "Уфа",
    "волгоград": "Волгоград",
    "волгограда": "Волгоград",
    "волгограде": "Волгоград",
    "саратов": "Саратов",
    "саратова": "Саратов",
    "саратове": "Саратов",
    "ульяновск": "Ульяновск",
    "тольятти": "Тольятти",
    "тольятти": "Тольятти",
    "набережные челны": "Набережные Челны",
    "пенза": "Пенза",
    "пензы": "Пенза",
    "пензе": "Пенза",
    # Юг России
    "краснодар": "Краснодар",
    "краснодара": "Краснодар",
    "краснодаре": "Краснодар",
    "ростов-на-дону": "Ростов-на-Дону",
    "ростова-на-дону": "Ростов-на-Дону",
    "ростов": "Ростов-на-Дону",
    "ростова": "Ростов-на-Дону",
    "ростове": "Ростов-на-Дону",
    "сочи": "Сочи",
    "ставрополь": "Ставрополь",
    "ставрополя": "Ставрополь",
    "астрахань": "Астрахань",
    "астрахани": "Астрахань",
    "махачкала": "Махачкала",
    # Центральная Россия
    "воронеж": "Воронеж",
    "воронежа": "Воронеж",
    "воронеже": "Воронеж",
    "белгород": "Белгород",
    "белгорода": "Белгород",
    "белгороде": "Белгород",
    "липецк": "Липецк",
    "тула": "Тула",
    "тулы": "Тула",
    "туле": "Тула",
    "тулу": "Тула",
    "рязань": "Рязань",
    "рязани": "Рязань",
    "ярославль": "Ярославль",
    "ярославля": "Ярославль",
    "ярославле": "Ярославль",
    "иваново": "Иваново",
    "кострома": "Кострома",
    "кострому": "Кострома",
    "калуга": "Калуга",
    "орел": "Орёл",
    "орёл": "Орёл",
    "курск": "Курск",
    "курска": "Курск",
    "тамбов": "Тамбов",
    # Урал
    "челябинск": "Челябинск",
    "челябинска": "Челябинск",
    "челябинске": "Челябинск",
    "магнитогорск": "Магнитогорск",
    "оренбург": "Оренбург",
    "оренбурга": "Оренбург",
    # Северо-Запад
    "мурманск": "Мурманск",
    "мурманска": "Мурманск",
    "архангельск": "Архангельск",
    "архангельска": "Архангельск",
    "вологда": "Вологда",
    "петрозаводск": "Петрозаводск",
    "калининград": "Калининград",
    "калининграда": "Калининград",
    "калининграде": "Калининград",
    "псков": "Псков",
    "великий новгород": "Великий Новгород",
    "новгород": "Великий Новгород",
}


def _normalize_delivery_city(value: str) -> str:
    cleaned = value.removeprefix("г.").strip(" .,;\"'")
    return KNOWN_DELIVERY_CITIES.get(cleaned.casefold().replace("ё", "е"), cleaned)


def _known_delivery_city_in_text(value: str) -> str | None:
    normalized = value.casefold().replace("ё", "е")
    for alias, city in sorted(KNOWN_DELIVERY_CITIES.items(), key=lambda item: len(item[0]), reverse=True):
        if re.search(rf"(?<![a-zа-я0-9]){re.escape(alias)}(?![a-zа-я0-9])", normalized):
            return city
    return None


def _extract_contextual_delivery_city(source_text: str) -> str | None:
    for match in re.finditer(
        r"\b(?:доставка|поставка|отгрузка|доставить|привезти|вез[её]м|везти)\b[^.;\n]{0,80}",
        source_text,
        re.IGNORECASE,
    ):
        city = _known_delivery_city_in_text(match.group(0))
        if city:
            return city
    return None


def _extract_standalone_delivery_city(source_text: str) -> str | None:
    for raw_line in source_text.splitlines():
        line = raw_line.strip(" .,;\"'")
        if not line:
            continue
        normalized = KNOWN_DELIVERY_CITIES.get(line.casefold().replace("ё", "е"))
        if normalized:
            return normalized
    return None


def _merge_missing_fields(result: dict[str, Any]) -> list[str]:
    product_type = result.get("product_type")
    allowed_missing = {
        "client_name",
        "object_name",
        "quantity",
        "delivery_date",
        "delivery_city",
    }
    if product_type in REQUIRED_PARAMS:
        allowed_missing.update(REQUIRED_PARAMS[product_type])
    if product_type == PRODUCT_AC_BOXES:
        allowed_missing.update({"размеры_короба", "толщина_кассеты"})

    missing: list[str] = []
    for item in result.get("missing", []):
        if isinstance(item, str) and item in allowed_missing and item not in missing:
            missing.append(item)

    if not result.get("client_name") and "client_name" not in missing:
        missing.append("client_name")
    if not result.get("object_name") and "object_name" not in missing:
        missing.append("object_name")
    params = result.get("params") or {}
    has_ac_box_positions = (
        product_type == PRODUCT_AC_BOXES
        and isinstance(params.get("positions"), list)
        and bool(params.get("positions"))
    )

    if not result.get("quantity") and not has_ac_box_positions and "quantity" not in missing:
        missing.append("quantity")
    if not result.get("delivery_date") and "delivery_date" not in missing:
        missing.append("delivery_date")
    if not result.get("delivery_city") and "delivery_city" not in missing:
        missing.append("delivery_city")

    if product_type in REQUIRED_PARAMS:
        if not has_ac_box_positions:
            for name in REQUIRED_PARAMS[product_type]:
                if not params.get(name) and name not in missing:
                    missing.append(name)
    if product_type == PRODUCT_AC_BOXES:
        if params.get("_dimensions_order_unconfirmed") and "размеры_короба" not in missing:
            missing.append("размеры_короба")
        if not params.get("толщина_кассеты") and "толщина_кассеты" not in missing:
            missing.append("толщина_кассеты")
    return missing


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.casefold())


def _infer_missing(product_type: str | None, params: dict[str, Any]) -> list[str]:
    if product_type not in REQUIRED_PARAMS:
        return []
    return [name for name in REQUIRED_PARAMS[product_type] if not params.get(name)]


def _strip_json_fence(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned
