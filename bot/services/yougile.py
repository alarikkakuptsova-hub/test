from __future__ import annotations

import aiohttp
from pathlib import Path

from bot.config import config
from bot.services.llm import (
    PRODUCT_AC_BOXES,
    PRODUCT_BALCONIES,
    PRODUCT_REECHED_CEILINGS,
    PRODUCT_REECHED_FACADES,
    PRODUCT_SMOKE_PASSAGES,
)

COLUMN_MAP = {
    PRODUCT_REECHED_FACADES: "a4e0fe0c-a6cc-43f0-b0dd-1758e9c60d26",
    PRODUCT_REECHED_CEILINGS: "8dff1230-29d0-4c15-84af-5ae2059419e8",
    PRODUCT_BALCONIES: "86808840-3106-4634-a46b-97d3ca168940",
    PRODUCT_AC_BOXES: "9cb0136b-aba1-4d4a-910c-4e9ab8ef0578",
    PRODUCT_SMOKE_PASSAGES: "e9190aa0-096d-4a07-8280-fc918168209c",
}
MANAGER_BOARD_ID = "ec7be52f-4133-4e3a-9af0-ba8007afce85"
MANAGER_COLUMN_ID = "34c221f0-7f56-46e8-a354-b911b6a4b202"  # Планирование задач
YOUGILE_BASE_URL = "https://ru.yougile.com/api-v2"

_session: aiohttp.ClientSession | None = None


def _get_session() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(
            headers={
                "Authorization": f"Bearer {config.YOUGILE_API_KEY}",
            }
        )
    return _session


async def create_card(product_type: str, contact_name: str, object_name: str, params: dict) -> str:
    column_id = COLUMN_MAP.get(product_type)
    if column_id is None:
        raise ValueError(f"Unknown product: {product_type}")

    payload = {
        "title": f"{object_name} — {product_type}",
        "columnId": column_id,
        "description": _build_description(contact_name, product_type, params),
    }
    return await _create_task(payload)


async def attach_offer_pdf(task_id: str, pdf_path: str) -> str:
    pdf_file = Path(pdf_path)
    if not pdf_file.exists():
        raise FileNotFoundError(pdf_path)

    upload = await _upload_file(pdf_file)
    full_url = str(upload["fullUrl"])
    await _post_chat_message(
        task_id,
        text=f"КП: {full_url}",
        text_html=f'<p>КП: <a href="{full_url}">{pdf_file.name}</a></p>',
        label="КП",
    )
    return full_url


async def create_manager_task(contact_name: str, product_type: str) -> str:
    payload = {
        "title": f"Связаться: {contact_name}",
        "columnId": MANAGER_COLUMN_ID,
        "description": f"Новый запрос по продукту: {product_type}",
    }
    return await _create_task(payload)


async def close_session() -> None:
    global _session
    if _session is not None and not _session.closed:
        await _session.close()
    _session = None


async def _create_task(payload: dict) -> str:
    session = _get_session()
    async with session.post(f"{YOUGILE_BASE_URL}/tasks", json=payload) as response:
        response.raise_for_status()
        data = await response.json()
    return str(data["id"])


async def _upload_file(pdf_file: Path) -> dict:
    session = _get_session()
    form = aiohttp.FormData()
    with pdf_file.open("rb") as fh:
        form.add_field("file", fh, filename=pdf_file.name, content_type="application/pdf")
        async with session.post(f"{YOUGILE_BASE_URL}/upload-file", data=form) as response:
            response.raise_for_status()
            return await response.json()


async def _post_chat_message(task_id: str, text: str, text_html: str, label: str) -> int:
    session = _get_session()
    payload = {
        "text": text,
        "textHtml": text_html,
        "label": label,
    }
    async with session.post(f"{YOUGILE_BASE_URL}/chats/{task_id}/messages", json=payload) as response:
        response.raise_for_status()
        data = await response.json()
    return int(data["id"])


def _build_description(contact_name: str, product_type: str, params: dict) -> str:
    lines = [f"Контакт: {contact_name}", f"Продукт: {product_type}", ""]
    lines.extend(f"- {key}: {value}" for key, value in params.items())
    return "\n".join(lines)
