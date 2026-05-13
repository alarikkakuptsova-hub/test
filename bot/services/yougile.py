from __future__ import annotations

import aiohttp
from datetime import datetime, timezone
import logging
import mimetypes
from pathlib import Path
import re
import tempfile
from typing import Any
from html import escape
from urllib.parse import unquote, urljoin, urlparse

from bot.config import config
from bot.products.registry import (
    CALCULATOR_CARD_TITLES,
    COLUMN_MAP,
    HISTORICAL_PRODUCT_NAMES,
    PRODUCT_AC_BOXES,
    PRODUCT_BALCONIES,
    PRODUCT_REECHED_CEILINGS,
    PRODUCT_REECHED_FACADES,
    PRODUCT_SMOKE_PASSAGES,
)

MANAGER_BOARD_ID = "ec7be52f-4133-4e3a-9af0-ba8007afce85"
MANAGER_COLUMN_ID = "34c221f0-7f56-46e8-a354-b911b6a4b202"  # Планирование задач
CALCULATORS_COLUMN_ID = "04bf7880-997f-4c42-819e-92c9bb7824ab"
YOUGILE_BASE_URL = "https://ru.yougile.com/api-v2"
YOUGILE_WEB_BASE_URL = "https://ru.yougile.com"
LEGACY_BALCONY_PRODUCT = "Балконы / ограждения"

_session: aiohttp.ClientSession | None = None
logger = logging.getLogger(__name__)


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
    product_type = _canonical_product_type(product_type)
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
    return await _attach_file_to_task(task_id, pdf_path, label="КП", description_prefix="КП")


async def attach_drawing(task_id: str, drawing_path: str) -> str:
    return await _attach_file_to_task(task_id, drawing_path, label="Чертёж", description_prefix="Чертёж")


async def append_drawing_selection(task_id: str, selection: dict[str, Any]) -> str:
    lines = _build_drawing_selection_notes(selection)
    for line in lines:
        await _append_description_link(task_id, line)
    return "drawing-selection-note"


async def create_manager_task(contact_name: str, product_type: str) -> str:
    payload = {
        "title": f"Связаться: {contact_name}",
        "columnId": MANAGER_COLUMN_ID,
        "description": f"Новый запрос по продукту: {product_type}",
    }
    return await _create_task(payload)


async def sync_calculator_file(local_path: str | Path, product_type: str) -> dict[str, Any]:
    local_file = Path(local_path)
    product_type = _canonical_product_type(product_type)
    task = await _find_calculator_task(product_type)
    remote_file = _select_calculator_file(task, local_file.name)
    if remote_file is None:
        raise FileNotFoundError(
            f"Calculator file '{local_file.name}' not found in YouGile task '{task.get('title')}'."
        )

    remote_dt = _remote_file_datetime(remote_file) or _task_updated_datetime(task)
    local_dt = _local_file_datetime(local_file)
    should_update = not local_file.exists() or (
        remote_dt is not None and (local_dt is None or remote_dt > local_dt)
    )

    if should_update:
        await _download_remote_file(remote_file["download_url"], local_file)

    return {
        "updated": should_update,
        "local_path": str(local_file),
        "task_id": str(task["id"]),
        "task_title": str(task["title"]),
        "remote_name": str(remote_file["name"]),
        "remote_updated_at": remote_dt.isoformat() if remote_dt else None,
        "local_updated_at": local_dt.isoformat() if local_dt else None,
    }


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


async def _attach_file_to_task(task_id: str, file_path: str, label: str, description_prefix: str) -> str:
    file = Path(file_path)
    if not file.exists():
        raise FileNotFoundError(file_path)

    upload = await _upload_file(file)
    full_url = str(upload["fullUrl"])
    note_html = _build_description_file_note(description_prefix, file.name, full_url)
    await _post_chat_message(
        task_id,
        text=f"{label}: {file.name}",
        text_html=f"<p>{note_html}</p>",
        label=label,
    )
    try:
        await _append_description_link(
            task_id,
            note_html,
        )
    except Exception:
        logger.exception("Failed to append %s link to YouGile task description", label)
    return full_url


async def _upload_file(file: Path) -> dict:
    session = _get_session()
    form = aiohttp.FormData()
    content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    with file.open("rb") as fh:
        form.add_field("file", fh, filename=file.name, content_type=content_type)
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


async def _append_description_link(task_id: str, line: str) -> None:
    session = _get_session()
    async with session.get(f"{YOUGILE_BASE_URL}/tasks/{task_id}") as response:
        response.raise_for_status()
        task = await response.json()

    current_description = str(task.get("description") or "").strip()
    updated_description = f"{current_description}\n{line}".strip() if current_description else line

    async with session.put(
        f"{YOUGILE_BASE_URL}/tasks/{task_id}",
        json={"description": updated_description},
    ) as response:
        response.raise_for_status()
        await response.json()


def _build_description_file_note(label: str, filename: str, full_url: str) -> str:
    return f'{escape(label)}: <a href="{escape(full_url, quote=True)}">{escape(filename)}</a>'


def _build_drawing_selection_notes(selection: dict[str, Any]) -> list[str]:
    source = selection.get("source_filename")
    page = selection.get("source_page")
    confidence = selection.get("confidence")
    reason = selection.get("reason")
    lines = []
    if source:
        page_suffix = f", страница {page}" if page else ""
        lines.append(f"Чертёж выбран: {source}{page_suffix}")
    if confidence:
        lines.append(f"Чертёж уверенность: {confidence}")
    if reason:
        lines.append(f"Чертёж причина выбора: {reason}")
    return lines


def _build_description(contact_name: str, product_type: str, params: dict) -> str:
    lines = [f"Контакт: {contact_name}", f"Продукт: {product_type}", ""]
    lines.extend(f"- {key}: {value}" for key, value in params.items())
    return "\n".join(lines)


def _canonical_product_type(product_type: str) -> str:
    return HISTORICAL_PRODUCT_NAMES.get(product_type, product_type)


async def _find_calculator_task(product_type: str) -> dict[str, Any]:
    titles = CALCULATOR_CARD_TITLES.get(product_type)
    if titles is None:
        raise ValueError(f"Unknown calculator product: {product_type}")

    tasks = await _list_tasks(CALCULATORS_COLUMN_ID)
    for task in tasks:
        if str(task.get("title") or "").strip() in titles:
            return task
    raise FileNotFoundError(f"YouGile calculator task not found: {', '.join(titles)}")


async def _list_tasks(column_id: str) -> list[dict[str, Any]]:
    session = _get_session()
    async with session.get(f"{YOUGILE_BASE_URL}/tasks", params={"columnId": column_id}) as response:
        response.raise_for_status()
        payload = await response.json()
    return _unwrap_task_list(payload)


def _unwrap_task_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("items", "content", "data", "tasks"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def _select_calculator_file(task: dict[str, Any], expected_name: str) -> dict[str, Any] | None:
    for file_item in _structured_task_files(task):
        if file_item["name"] == expected_name:
            return file_item
    for file_item in _description_task_files(task):
        if file_item["name"] == expected_name:
            return file_item
    return None


def _structured_task_files(task: dict[str, Any]) -> list[dict[str, Any]]:
    files = task.get("files")
    if not isinstance(files, list):
        return []

    result: list[dict[str, Any]] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        name = _remote_file_name(item)
        download_url = item.get("fullUrl") or item.get("url")
        if not name or not download_url or not _is_excel_file(name):
            continue
        result.append(
            {
                "name": name,
                "download_url": _normalize_download_url(str(download_url)),
                "updated_at": _first_present(
                    item,
                    ("updatedAt", "uploadedAt", "createdAt", "date", "modifiedAt"),
                ),
            }
        )
    return result


def _description_task_files(task: dict[str, Any]) -> list[dict[str, Any]]:
    description = str(task.get("description") or "")
    urls = re.findall(r'https?://[^\s<>"]+', description)
    result: list[dict[str, Any]] = []
    for url in urls:
        name = _filename_from_url(url)
        if not name or not _is_excel_file(name):
            continue
        result.append(
            {
                "name": name,
                "download_url": _normalize_download_url(url),
                "updated_at": None,
            }
        )
    return result


def _remote_file_name(item: dict[str, Any]) -> str | None:
    for key in ("name", "fileName", "filename", "title"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for key in ("fullUrl", "url"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return _filename_from_url(value)
    return None


def _filename_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    path = unquote(parsed.path)
    name = Path(path).name
    return name or None


def _is_excel_file(filename: str) -> bool:
    return Path(filename).suffix.lower() in {".xlsx", ".xlsm", ".xls"}


def _normalize_download_url(url: str) -> str:
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return urljoin(f"{YOUGILE_WEB_BASE_URL}/", url.lstrip("/"))


def _remote_file_datetime(file_item: dict[str, Any]) -> datetime | None:
    return _parse_datetime(file_item.get("updated_at"))


def _task_updated_datetime(task: dict[str, Any]) -> datetime | None:
    return _parse_datetime(_first_present(task, ("updatedAt", "createdAt", "modifiedAt")))


def _local_file_datetime(path: Path) -> datetime | None:
    if not path.exists():
        return None
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)


def _first_present(source: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = source.get(key)
        if value not in (None, ""):
            return value
    return None


def _parse_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        timestamp = float(value)
        if timestamp > 10_000_000_000:
            timestamp /= 1000.0
        return datetime.fromtimestamp(timestamp, tz=timezone.utc)
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return None
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


async def _download_remote_file(url: str, destination: Path) -> None:
    session = _get_session()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(delete=False, dir=destination.parent, suffix=destination.suffix) as tmp:
        temp_path = Path(tmp.name)

    try:
        async with session.get(url) as response:
            response.raise_for_status()
            with temp_path.open("wb") as fh:
                async for chunk in response.content.iter_chunked(1024 * 64):
                    fh.write(chunk)
        temp_path.replace(destination)
    finally:
        if temp_path.exists():
            temp_path.unlink()
