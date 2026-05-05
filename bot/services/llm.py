from __future__ import annotations

import asyncio
import json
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
}

PRODUCT_REECHED_FACADES = "Реечные фасады"
PRODUCT_REECHED_CEILINGS = "Реечные потолки"
PRODUCT_BALCONIES = "Балконы / ограждения"
PRODUCT_AC_BOXES = "Короба кондиционеров"
PRODUCT_SMOKE_PASSAGES = "Незадымляемые переходы"

# Только эти два продукта имеют поле "материал" и только из этих материалов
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
        "длина": ("КП", "B5"),
        "высота": ("КП", "B6"),
        "материал": ("КП", "B7"),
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
    PRODUCT_BALCONIES: ["длина", "высота", "материал"],
    PRODUCT_AC_BOXES: ["длина", "ширина", "глубина"],
    PRODUCT_SMOKE_PASSAGES: ["длина", "ширина", "тип"],
}


async def extract_params(text: str, product_type: str | None = None) -> dict[str, Any]:
    async with stt_llm_lock:
        loop = asyncio.get_running_loop()
        response_text = await loop.run_in_executor(None, _call_ollama, text, product_type)
    return _parse_response(response_text)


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
        timeout=60.0,
    )
    response.raise_for_status()
    payload = response.json()
    return str(payload.get("response", ""))


def _build_prompt(text: str, product_type: str | None) -> str:
    product_hint = product_type or "auto-detect"
    catalog = ", ".join(PARAM_MAP)
    return (
        "You extract structured order parameters from Russian construction requests. "
        "Return only JSON with keys: product_type, params, missing, client_name, client_phone, object_name, quantity. "
        f"Known product types: {catalog}. "
        f"Preferred product type: {product_hint}. "
        "If product is unknown, return product_type as null. "
        "object_name: name of the construction site or residential complex (e.g. 'ЖК Семейный'). "
        "quantity: number of units requested (integer or null). "
        "For products with material field, normalize: "
        "'оцинковка'/'цинк'/'оцинкованный' → 'оцинкованный металл'; "
        "'черный'/'чм'/'черный металл'/'чёрный' → 'черный металл'. "
        "Always extract the material as stated by the client, even if not in the valid list. "
        f"Request text: {text}"
    )


def is_material_supported(product_type: str | None, params: dict) -> bool:
    if product_type not in PRODUCTS_WITH_MATERIAL:
        return True
    material = params.get("материал", "").strip().lower()
    if not material:
        return True  # пустой — будет запрошен отдельно
    return material in ALLOWED_MATERIALS


def _parse_response(raw_text: str) -> dict[str, Any]:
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

    missing = payload.get("missing")
    if isinstance(missing, list):
        result["missing"] = [item for item in missing if isinstance(item, str)]
    else:
        result["missing"] = _infer_missing(result["product_type"], result["params"])

    return result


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
