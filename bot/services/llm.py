from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx

from bot.config import config
from bot.locks import stt_llm_lock

OLLAMA_MODEL = "qwen2.5:7b"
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

PRODUCT_REECHED_FACADES = "Реечные фасады"
PRODUCT_REECHED_CEILINGS = "Реечные потолки"
PRODUCT_BALCONIES = "Балконы / ограждения"
PRODUCT_AC_BOXES = "Короба кондиционеров"
PRODUCT_SMOKE_PASSAGES = "Незадымляемые переходы"

# Только эти два продукта имеют поле "материал" и только из этих материалов.
ALLOWED_MATERIALS = frozenset({"черный металл", "оцинкованный металл"})
PRODUCTS_WITH_MATERIAL = frozenset({PRODUCT_BALCONIES, PRODUCT_REECHED_FACADES})

PARAM_MAP: dict[str, dict[str, tuple[str, str]]] = {
    PRODUCT_REECHED_FACADES: {
        "длина": ("КП", "B5"),
        "высота": ("КП", "B6"),
        "материал": ("КП", "B7"),
    },
    PRODUCT_REECHED_CEILINGS: {
        "длина": ("КП", "B5"),
        "ширина": ("КП", "B6"),
        "цвет": ("КП", "B7"),
    },
    PRODUCT_BALCONIES: {
        "длина": ("Балконы", "C4"),
        "высота_общая": ("Балконы", "C5"),
        "цвет": ("Балконы", "C10"),
        "количество": ("Балконы", "C15"),
    },
    PRODUCT_AC_BOXES: {
        "длина": ("КП", "B5"),
        "ширина": ("КП", "B6"),
        "глубина": ("КП", "B7"),
    },
    PRODUCT_SMOKE_PASSAGES: {
        "длина": ("КП", "B5"),
        "ширина": ("КП", "B6"),
        "тип": ("КП", "B7"),
    },
}

REQUIRED_PARAMS: dict[str, list[str]] = {
    PRODUCT_REECHED_FACADES: ["длина", "высота", "материал"],
    PRODUCT_REECHED_CEILINGS: ["длина", "ширина", "цвет"],
    PRODUCT_BALCONIES: ["длина"],
    PRODUCT_AC_BOXES: ["длина", "ширина", "глубина"],
    PRODUCT_SMOKE_PASSAGES: ["длина", "ширина", "тип"],
}

PRODUCT_ALIASES: dict[str, tuple[str, ...]] = {
    PRODUCT_REECHED_FACADES: ("реечные фасады", "фасады"),
    PRODUCT_REECHED_CEILINGS: ("реечные потолки", "потолки"),
    PRODUCT_BALCONIES: ("балконы / ограждения", "балконные ограждения", "ограждения"),
    PRODUCT_AC_BOXES: ("короба кондиционеров", "короба для кондиционеров", "короба"),
    PRODUCT_SMOKE_PASSAGES: ("незадымляемые переходы", "переходы"),
}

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
}

PARAM_PATTERNS: dict[str, tuple[str, ...]] = {
    "длина": (r"длина\s*[:=]?\s*(\d+)", r"\bдл\.?\s*(\d+)"),
    "высота": (r"высота\s*[:=]?\s*(\d+)", r"\bвыс\.\s*(\d+)"),
    "ширина": (r"ширина\s*[:=]?\s*(\d+)", r"\bшир\.\s*(\d+)"),
    "глубина": (r"глубина\s*[:=]?\s*(\d+)"),
    "цвет": (r"цвет\s*[:=]?\s*([^.,;\n]+)",),
    "тип": (r"тип\s*[:=]?\s*([^.,;\n]+)",),
    "материал": (r"материал\s*[:=]?\s*([^.,;\n]+)",),
    "цвет": (r"цвет\s*[:=]?\s*([^.,;\n]+)",),
}


async def extract_params(text: str, product_type: str | None = None) -> dict[str, Any]:
    pre_result = _pre_extract_from_text(text, product_type)
    if _is_pre_result_complete(pre_result) or _should_skip_ollama(text, pre_result):
        return pre_result

    async with stt_llm_lock:
        loop = asyncio.get_running_loop()
        response_text = await loop.run_in_executor(
            None,
            _call_ollama,
            text,
            pre_result["product_type"] or product_type,
        )

    llm_result = _parse_response(response_text, text)
    return _merge_results(pre_result, llm_result)


def _call_ollama(text: str, product_type: str | None = None) -> str:
    prompt = _build_prompt(text, product_type)
    response = httpx.post(
        f"{config.OLLAMA_BASE_URL}/api/generate",
        json={
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "format": "json",
        },
        timeout=120.0,
    )
    response.raise_for_status()
    payload = response.json()
    return str(payload.get("response", ""))


def _build_prompt(text: str, product_type: str | None) -> str:
    product_hint = product_type or "auto-detect"
    catalog = _build_catalog_hint()
    return (
        "Ты извлекаешь структурированные параметры заказа из русскоязычных строительных заявок. "
        "Верни только JSON без пояснений и без markdown. "
        "JSON должен содержать ровно ключи: product_type, params, missing, client_name, client_phone, object_name, quantity, delivery_date, delivery_city. "
        f"Предпочтительный тип продукта: {product_hint}. "
        "Если продукт не распознан, верни product_type = null. "
        "Каталог продуктов и допустимые русские ключи params:\n"
        f"{catalog}\n"
        "ВАЖНО: все ключи внутри params должны быть ТОЛЬКО на русском языке и только из каталога выше. "
        "Нельзя использовать английские ключи вроде length, width, height, material, quantity.\n"
        "Если в тексте заявки встречается точное название продукта из каталога, скопируй его в product_type без изменений.\n"
        "Не придумывай близкий по смыслу продукт и не заменяй один продукт на другой.\n"
        "object_name = название объекта, ЖК, стройки или проекта (например, 'ЖК Семейный').\n"
        "Если есть слова 'объект', 'ЖК', 'стройка', 'проект', обычно следующее название и есть object_name.\n"
        "Если есть шаблон 'Объект: ...', возьми значение после двоеточия как object_name.\n"
        "quantity = количество изделий, секций или единиц заказа. quantity не является размером в мм, см или м. "
        "Если в тексте есть 'длина 2000' или 'высота 1200', это размеры, а не quantity.\n"
        "Если есть слова 'количество', 'штук', 'шт', 'секций', число рядом с ними обычно и есть quantity.\n"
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
        "\"product_type\":\"Балконы / ограждения\","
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
        "Запрос: 'Тип продукта: Балконы / ограждения. Объект: ЖК Тест. Клиент: ООО Тест. "
        "Телефон: 79991234567. Количество: 5. Длина: 2000. Желаемая дата поставки: 25.05.2026. Город поставки: Владивосток.'\n"
        "Ответ:\n"
        "{"
        "\"product_type\":\"Балконы / ограждения\","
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


def _pre_extract_from_text(text: str, product_type: str | None = None) -> dict[str, Any]:
    result = FALLBACK_RESULT.copy()
    result["product_type"] = _resolve_product_type(text, product_type)
    result["client_name"] = _extract_client_name(text)
    result["client_phone"] = _extract_phone(text)
    result["object_name"] = _extract_object_name(text)
    result["quantity"] = _extract_quantity(text)
    result["delivery_date"] = _extract_delivery_date(text)
    result["delivery_city"] = _extract_delivery_city(text)
    result["params"] = _extract_params_from_text(text, result["product_type"])
    result["missing"] = _merge_missing_fields(result)
    return result


def _extract_params_from_text(text: str, product_type: str | None) -> dict[str, Any]:
    candidate_keys = REQUIRED_PARAMS.get(product_type, [])
    params: dict[str, Any] = {}

    for key in candidate_keys:
        for pattern in PARAM_PATTERNS.get(key, ()):
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                params[key] = match.group(1).strip(" \"'")
                break

    if "материал" in candidate_keys and "материал" not in params:
        lowered = text.casefold()
        if "оцинков" in lowered or "цинк" in lowered:
            params["материал"] = "оцинкованный металл"
        elif "чёрн" in lowered or "черн" in lowered or "чм" in lowered:
            params["материал"] = "черный металл"

    return params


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
    if not pre_result.get("params"):
        return False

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
    result["client_phone"] = payload.get("client_phone")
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

    for product_name, aliases in PRODUCT_ALIASES.items():
        for alias in aliases:
            if alias in normalized_text:
                return product_name
    return current_product_type if isinstance(current_product_type, str) else None


def _extract_client_name(source_text: str) -> str | None:
    labeled = _extract_labeled_value(source_text, ("клиент", "заказчик", "контрагент"))
    if labeled:
        return labeled

    company = re.search(r"\b(ООО|ИП|АО)\s+[^.,;\n]+", source_text)
    if company:
        return company.group(0).strip(" \"'")
    return None


def _extract_labeled_value(source_text: str, labels: tuple[str, ...]) -> str | None:
    for label in labels:
        match = re.search(rf"(?:^|[.;\n])\s*{label}\s*:\s*([^.;\n]+)", source_text, re.IGNORECASE)
        if match:
            value = match.group(1).strip(" \"'")
            if value:
                return value
    return None


def _extract_object_name(source_text: str) -> str | None:
    labeled = _extract_labeled_value(source_text, ("объект",))
    if labeled:
        return labeled

    match = re.search(r"(ЖК\s+[A-Za-zА-Яа-яЁё0-9\- ]+)", source_text)
    if match:
        return match.group(1).strip(" .,;")
    return None


def _extract_phone(source_text: str) -> str | None:
    labeled = re.search(r"(?:телефон|phone)\s*:\s*(\+?\d[\d\-\s\(\)]{8,}\d)", source_text, re.IGNORECASE)
    if labeled:
        return re.sub(r"[^\d+]", "", labeled.group(1))

    match = re.search(r"(\+?\d[\d\-\s\(\)]{8,}\d)", source_text)
    if not match:
        return None
    return re.sub(r"[^\d+]", "", match.group(1))


def _extract_quantity(source_text: str) -> int | None:
    labeled = re.search(r"(?:количество)\s*:\s*(\d+)", source_text, re.IGNORECASE)
    if labeled:
        return int(labeled.group(1))

    with_units = re.search(r"(\d+)\s*(?:штук|шт|секций|единиц)", source_text, re.IGNORECASE)
    if with_units:
        return int(with_units.group(1))
    return None


def _extract_delivery_date(source_text: str) -> str | None:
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
    return None


def _extract_delivery_city(source_text: str) -> str | None:
    labeled = _extract_labeled_value(source_text, ("город поставки", "город"))
    if labeled:
        return labeled.removeprefix("г.").strip()

    inline = re.search(r"\bг\.\s*([A-Za-zА-Яа-яЁё\- ]+)", source_text)
    if inline:
        return inline.group(1).strip(" .,;")
    return None


def _merge_missing_fields(result: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for item in result.get("missing", []):
        if isinstance(item, str) and item not in missing:
            missing.append(item)

    if not result.get("client_name") and "client_name" not in missing:
        missing.append("client_name")
    if not result.get("object_name") and "object_name" not in missing:
        missing.append("object_name")
    if not result.get("quantity") and "quantity" not in missing:
        missing.append("quantity")
    if not result.get("delivery_date") and "delivery_date" not in missing:
        missing.append("delivery_date")
    if not result.get("delivery_city") and "delivery_city" not in missing:
        missing.append("delivery_city")

    product_type = result.get("product_type")
    params = result.get("params") or {}
    if product_type in REQUIRED_PARAMS:
        for name in REQUIRED_PARAMS[product_type]:
            if not params.get(name) and name not in missing:
                missing.append(name)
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
