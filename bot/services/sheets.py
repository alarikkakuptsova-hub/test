from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from bot.config import config

COLOR_WHITE = {"red": 1, "green": 1, "blue": 1}
COLOR_GRAY = {"red": 0.6, "green": 0.6, "blue": 0.6}
COLOR_PRIORITY = {"red": 0.8784314, "green": 0.4, "blue": 0.4}
COLOR_IN_PROGRESS = {"red": 1, "green": 0.8980392, "blue": 0.6}
COLOR_GREEN = {"red": 0.41568628, "green": 0.65882355, "blue": 0.30980393}
LEGACY_COLOR_GREEN = {"red": 0.56, "green": 0.93, "blue": 0.56}
COLOR_TOLERANCE = 0.01

SHEET_NAME = "План МОП по СО (копия)"
TASK_HEADER_ROW = 7
TASK_START_COL = 4
TASK_END_COL = 15
REQUEST_ID_COL = 3
STEP_COLUMN_MAP = {
    "КП": 4,
    "Счет+Договор": 5,
    "Запрос на сроки производства": 6,
    "Запрос логистам на стоимость доставки": 7,
    "Спецификация": 8,
    "Оплата": 9,
    "Чертеж от Александра": 10,
    "Заказ на производство": 11,
    "Заказ на закуп": 12,
    "Контроль сроков производства": 13,
    "Запрос логистам на доставку": 14,
    "Отгрузка УПД": 15,
}

STEP_LABEL_BY_COLUMN = {value: key for key, value in STEP_COLUMN_MAP.items()}

_service: Any | None = None
_sheet_id: int | None = None


async def write_kp_date(
    object_name: str,
    contact_name: str,
    product_type: str,
    params: dict | None = None,
    delivery_city: str | None = None,
    request_id: int | str | None = None,
) -> int:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None,
        _write_kp_date_sync,
        object_name,
        contact_name,
        product_type,
        params,
        delivery_city,
        request_id,
    )


async def write_next_step_date(row: int, col: int, date_str: str) -> None:
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, _write_next_step_date_sync, row, col, date_str)


async def mark_done(row: int, col: int) -> None:
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, _mark_done_sync, row, col)


async def get_digest_rows() -> dict[str, list]:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _get_digest_rows_sync)


async def get_done_today_rows() -> list:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _get_done_today_rows_sync)


def get_service() -> Any:
    global _service
    if _service is None:
        from google.oauth2.service_account import Credentials
        from googleapiclient.discovery import build

        credentials = Credentials.from_service_account_file(
            config.GOOGLE_SERVICE_ACCOUNT_JSON,
            scopes=["https://www.googleapis.com/auth/spreadsheets"],
        )
        _service = build("sheets", "v4", credentials=credentials)
    return _service


def _get_sheet_id(service: Any) -> int:
    global _sheet_id
    if _sheet_id is None:
        meta = service.spreadsheets().get(spreadsheetId=config.GOOGLE_SHEETS_ID).execute()
        for s in meta.get("sheets", []):
            if s["properties"]["title"] == SHEET_NAME:
                _sheet_id = s["properties"]["sheetId"]
                break
        if _sheet_id is None:
            raise ValueError(f"Sheet '{SHEET_NAME}' not found in spreadsheet")
    return _sheet_id


def _write_kp_date_sync(
    object_name: str,
    contact_name: str,
    product_type: str,
    params: dict | None = None,
    delivery_city: str | None = None,
    request_id: int | str | None = None,
) -> int:
    service = get_service()
    sheet_id = _get_sheet_id(service)
    today = _today_str()

    if request_id is not None:
        existing_row = _find_request_row(service, request_id)
        if existing_row is not None:
            return existing_row

    col_a = _get_col_a_with_format(service)

    # --- Find or create Object row (bold) ---
    obj_row = next((r for r, v, b in col_a if b and v == object_name), None)
    if obj_row is None:
        last_row = col_a[-1][0] if col_a else 0
        obj_row = last_row + 1
        _insert_sheet_row(service, sheet_id, obj_row)
        _write_cell(service, row=obj_row - 1, col=0, value=object_name)
        _set_bold(service, sheet_id, obj_row)
        col_a.append((obj_row, object_name, True))

    # Object block ends at the next bold row (exclusive)
    next_obj_row = next((r for r, v, b in col_a if b and r > obj_row), None)

    def in_obj_block(r: int) -> bool:
        return r > obj_row and (next_obj_row is None or r < next_obj_row)

    # --- Find or create Contractor row (non-bold, within object block) ---
    contact_row = next((r for r, v, b in col_a if not b and in_obj_block(r) and v == contact_name), None)
    if contact_row is None:
        last_in_block = max((r for r, v, b in col_a if in_obj_block(r)), default=obj_row)
        contact_row = last_in_block + 1
        _insert_sheet_row(service, sheet_id, contact_row)
        _write_cell(service, row=contact_row - 1, col=0, value=contact_name)
        # Shift all rows in col_a that are >= contact_row
        col_a = [(r + 1 if r >= contact_row else r, v, b) for r, v, b in col_a]
        col_a.append((contact_row, contact_name, False))

    # Rebuild next_obj_row after possible insertion shift
    next_obj_row_updated = next((r for r, v, b in col_a if b and r > obj_row), None)

    def in_obj_block_updated(r: int) -> bool:
        return r > obj_row and (next_obj_row_updated is None or r < next_obj_row_updated)

    # --- Insert Product row after the last existing row under this contractor ---
    last_under_contact = max(
        (r for r, v, b in col_a if r > contact_row and in_obj_block_updated(r)),
        default=contact_row,
    )
    product_row = last_under_contact + 1
    _insert_sheet_row(service, sheet_id, product_row)
    product_desc = _build_product_desc(product_type, params)
    _write_cell(service, row=product_row - 1, col=0, value=product_desc)
    if delivery_city:
        _write_cell(service, row=product_row - 1, col=1, value=delivery_city)
    if request_id is not None:
        _write_cell(service, row=product_row - 1, col=REQUEST_ID_COL, value=str(request_id))

    # Write КП date in column E (index 4) — white cell
    _write_cell(service, row=product_row - 1, col=4, value=today)
    _paint_cell(service, row=product_row - 1, col=4, color=COLOR_WHITE)

    return product_row


def _find_request_row(service: Any, request_id: int | str) -> int | None:
    column = _column_letter(REQUEST_ID_COL + 1)
    response = (
        service.spreadsheets()
        .values()
        .get(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            range=f"{SHEET_NAME}!{column}:{column}",
        )
        .execute()
    )
    needle = str(request_id)
    for index, row in enumerate(response.get("values", []), start=1):
        if row and str(row[0]).strip() == needle:
            return index
    return None


def _write_next_step_date_sync(row: int, col: int, date_str: str) -> None:
    service = get_service()
    _write_cell(service, row=row - 1, col=col, value=date_str)
    _paint_cell(service, row=row - 1, col=col, color=COLOR_GRAY)


def _mark_done_sync(row: int, col: int) -> None:
    service = get_service()
    _paint_cell(service, row=row - 1, col=col, color=COLOR_GREEN)


def _get_digest_rows_sync() -> dict[str, list]:
    rows = _get_sheet_rows_with_format()
    headers = _task_headers(rows)
    result = {"overdue": [], "today": []}
    today = date.today()

    for item in _iter_task_cells(rows, headers):
        parsed_date = _parse_sheet_date(item["date"])
        if parsed_date is None or _is_done_color(item.get("color")):
            continue
        if parsed_date < today:
            result["overdue"].append(item)
        elif parsed_date == today:
            result["today"].append(item)

    return result


def _get_done_today_rows_sync() -> list:
    rows = _get_sheet_rows_with_format()
    headers = _task_headers(rows)
    today = date.today()
    result = []

    for item in _iter_task_cells(rows, headers):
        parsed_date = _parse_sheet_date(item["date"])
        if parsed_date == today and _is_done_color(item.get("color")):
            result.append(item)

    return result


def _get_sheet_rows_with_format() -> list[dict[str, Any]]:
    service = get_service()
    response = (
        service.spreadsheets()
        .get(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            ranges=[SHEET_NAME],
            includeGridData=True,
            fields=(
                "sheets.data.rowData.values.formattedValue,"
                "sheets.data.rowData.values.userEnteredFormat.backgroundColor,"
                "sheets.data.rowData.values.userEnteredFormat.textFormat.bold"
            ),
        )
        .execute()
    )
    return response.get("sheets", [{}])[0].get("data", [{}])[0].get("rowData", [])


def _task_headers(rows: list[dict[str, Any]]) -> dict[int, str]:
    if len(rows) < TASK_HEADER_ROW:
        return {}
    values = rows[TASK_HEADER_ROW - 1].get("values", [])
    headers = {}
    for col in range(TASK_START_COL, min(TASK_END_COL, len(values) - 1) + 1):
        label = (values[col].get("formattedValue") or "").strip()
        if label:
            headers[col] = label
    return headers


def _iter_task_cells(rows: list[dict[str, Any]], headers: dict[int, str]) -> list[dict[str, Any]]:
    current_object: str | None = None
    current_contractor: str | None = None
    items = []

    for index, row_data in enumerate(rows, start=1):
        if index <= TASK_HEADER_ROW:
            continue
        values = row_data.get("values", [])
        if not values:
            continue

        cell_a = values[0] if values else {}
        label = (cell_a.get("formattedValue") or "").strip()
        bold = bool(cell_a.get("userEnteredFormat", {}).get("textFormat", {}).get("bold", False))

        if label and bold:
            current_object = label
            current_contractor = None
            continue

        if not _has_task_dates(values, headers):
            if label:
                current_contractor = label
            continue

        for col, step_type in headers.items():
            if col >= len(values):
                continue
            cell = values[col]
            formatted_value = (cell.get("formattedValue") or "").strip()
            if not formatted_value:
                continue
            if _parse_sheet_date(formatted_value) is None:
                continue

            items.append({
                "row": index,
                "col": col,
                "date": formatted_value,
                "step_type": step_type,
                "object_name": current_object,
                "contractor_name": current_contractor,
                "product_name": label,
                "status": _task_status(_cell_color(cell)),
                "color": _cell_color(cell),
                "values": values,
            })

    return items


def _write_cell(service: Any, row: int, col: int, value: str) -> None:
    range_name = f"{SHEET_NAME}!{_column_letter(col + 1)}{row + 1}"
    (
        service.spreadsheets()
        .values()
        .update(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            range=range_name,
            valueInputOption="USER_ENTERED",
            body={"values": [[value]]},
        )
        .execute()
    )


def _paint_cell(service: Any, row: int, col: int, color: dict[str, float]) -> None:
    (
        service.spreadsheets()
        .batchUpdate(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            body={
                "requests": [
                    {
                        "repeatCell": {
                            "range": {
                                "sheetId": _get_sheet_id(service),
                                "startRowIndex": row,
                                "endRowIndex": row + 1,
                                "startColumnIndex": col,
                                "endColumnIndex": col + 1,
                            },
                            "cell": {"userEnteredFormat": {"backgroundColor": color}},
                            "fields": "userEnteredFormat.backgroundColor",
                        }
                    }
                ]
            },
        )
        .execute()
    )


def _extract_row_number(updated_range: str) -> int:
    tail = updated_range.split("!")[-1].split(":")[0]
    digits = "".join(char for char in tail if char.isdigit())
    return int(digits)


def _today_str() -> str:
    return datetime.now(UTC).strftime("%d.%m.%Y")


def _parse_sheet_date(value: str) -> date | None:
    try:
        return datetime.strptime(value, "%d.%m.%Y").date()
    except ValueError:
        return None


def _cell_color(cell: dict[str, Any]) -> dict[str, float] | None:
    return cell.get("userEnteredFormat", {}).get("backgroundColor")


def _color_equals(actual: dict[str, float] | None, expected: dict[str, float]) -> bool:
    if actual is None:
        return False
    return all(abs(actual.get(key, 0) - expected[key]) <= COLOR_TOLERANCE for key in expected)


def _is_done_color(actual: dict[str, float] | None) -> bool:
    return _color_equals(actual, COLOR_GREEN) or _color_equals(actual, LEGACY_COLOR_GREEN)


def _task_status(actual: dict[str, float] | None) -> str:
    if _color_equals(actual, COLOR_GRAY):
        return "В плане"
    if _color_equals(actual, COLOR_PRIORITY):
        return "Приоритет"
    if _color_equals(actual, COLOR_IN_PROGRESS):
        return "В работе"
    if _is_done_color(actual):
        return "Готово"
    return "Без статуса"


def _get_col_a_with_format(service: Any) -> list[tuple[int, str, bool]]:
    response = (
        service.spreadsheets()
        .get(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            ranges=[f"{SHEET_NAME}!A:A"],
            includeGridData=True,
            fields="sheets.data.rowData.values.formattedValue,sheets.data.rowData.values.userEnteredFormat.textFormat.bold",
        )
        .execute()
    )
    rows = response.get("sheets", [{}])[0].get("data", [{}])[0].get("rowData", [])
    result: list[tuple[int, str, bool]] = []
    for idx, row_data in enumerate(rows, start=1):
        cells = row_data.get("values", [])
        if not cells:
            continue
        cell = cells[0]
        value = (cell.get("formattedValue") or "").strip()
        if not value:
            continue
        bold = bool(cell.get("userEnteredFormat", {}).get("textFormat", {}).get("bold", False))
        result.append((idx, value, bold))
    return result


def _insert_sheet_row(service: Any, sheet_id: int, before_row_1based: int) -> None:
    row_0based = before_row_1based - 1
    (
        service.spreadsheets()
        .batchUpdate(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            body={
                "requests": [
                    {
                        "insertDimension": {
                            "range": {
                                "sheetId": sheet_id,
                                "dimension": "ROWS",
                                "startIndex": row_0based,
                                "endIndex": row_0based + 1,
                            },
                            "inheritFromBefore": False,
                        }
                    }
                ]
            },
        )
        .execute()
    )


def _set_bold(service: Any, sheet_id: int, row_1based: int) -> None:
    row_0based = row_1based - 1
    (
        service.spreadsheets()
        .batchUpdate(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            body={
                "requests": [
                    {
                        "repeatCell": {
                            "range": {
                                "sheetId": sheet_id,
                                "startRowIndex": row_0based,
                                "endRowIndex": row_0based + 1,
                                "startColumnIndex": 0,
                                "endColumnIndex": 1,
                            },
                            "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                            "fields": "userEnteredFormat.textFormat.bold",
                        }
                    }
                ]
            },
        )
        .execute()
    )


def _build_product_desc(product_type: str, params: dict | None) -> str:
    if not params:
        return product_type
    key_params = {k: v for k, v in params.items() if k in ("длина", "высота", "ширина", "количество")}
    if not key_params:
        return product_type
    parts = ", ".join(f"{k} {v}" for k, v in key_params.items())
    return f"{product_type} ({parts})"


def _has_task_dates(values: list[dict[str, Any]], headers: dict[int, str]) -> bool:
    for col in headers:
        if col >= len(values):
            continue
        value = (values[col].get("formattedValue") or "").strip()
        if _parse_sheet_date(value) is not None:
            return True
    return False


def _is_product_row(values: list[dict[str, Any]]) -> bool:
    label = (values[0].get("formattedValue") or "").strip() if values else ""
    if not label:
        return False
    if any((cell.get("formattedValue") or "").strip() for cell in values[1:]):
        return True
    if any(_cell_color(cell) is not None for cell in values[6:9]):
        return True
    return False


def _column_letter(number: int) -> str:
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters
