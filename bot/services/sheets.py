from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from bot.config import config

COLOR_WHITE = {"red": 1, "green": 1, "blue": 1}
COLOR_GRAY = {"red": 0.85, "green": 0.85, "blue": 0.85}
COLOR_GREEN = {"red": 0.56, "green": 0.93, "blue": 0.56}

SHEET_NAME = "План МОП по СО (копия)"
STEP_COLUMN_MAP = {
    "Счет+Договор": 5,
    "Монтаж": 6,
    "Другое": 7,
}

_service: Any | None = None
_sheet_id: int | None = None


async def write_kp_date(contact_name: str, product_type: str) -> int:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _write_kp_date_sync, contact_name, product_type)


async def write_next_step_date(row: int, col: int, date_str: str) -> None:
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, _write_next_step_date_sync, row, col, date_str)


async def mark_done(row: int, col: int) -> None:
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, _mark_done_sync, row, col)


async def get_digest_rows() -> dict[str, list]:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _get_digest_rows_sync)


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


def _write_kp_date_sync(contact_name: str, product_type: str) -> int:
    service = get_service()
    today = _today_str()
    values = [[contact_name, product_type, today]]

    append_response = (
        service.spreadsheets()
        .values()
        .append(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            range=f"{SHEET_NAME}!A:C",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": values},
        )
        .execute()
    )
    row = _extract_row_number(append_response["updates"]["updatedRange"])
    _paint_cell(service, row=row - 1, col=2, color=COLOR_WHITE)
    return row


def _write_next_step_date_sync(row: int, col: int, date_str: str) -> None:
    service = get_service()
    _write_cell(service, row=row - 1, col=col, value=date_str)
    _paint_cell(service, row=row - 1, col=col, color=COLOR_GRAY)


def _mark_done_sync(row: int, col: int) -> None:
    service = get_service()
    _paint_cell(service, row=row - 1, col=col, color=COLOR_GREEN)


def _get_digest_rows_sync() -> dict[str, list]:
    service = get_service()
    response = (
        service.spreadsheets()
        .get(
            spreadsheetId=config.GOOGLE_SHEETS_ID,
            ranges=[SHEET_NAME],
            includeGridData=True,
            fields="sheets.data.rowData.values.formattedValue,sheets.data.rowData.values.userEnteredFormat.backgroundColor",
        )
        .execute()
    )
    rows = response.get("sheets", [{}])[0].get("data", [{}])[0].get("rowData", [])
    result = {"overdue": [], "today": [], "no_plan": []}
    today = date.today()

    for index, row_data in enumerate(rows, start=1):
        values = row_data.get("values", [])
        if not values:
            continue

        next_step_cells = values[5:8]
        gray_cells = [cell for cell in next_step_cells if _color_equals(_cell_color(cell), COLOR_GRAY)]
        green_cells = [cell for cell in next_step_cells if _color_equals(_cell_color(cell), COLOR_GREEN)]

        if not gray_cells and not green_cells:
            result["no_plan"].append({"row": index, "values": values})
            continue

        for offset, cell in enumerate(next_step_cells, start=5):
            formatted_value = cell.get("formattedValue")
            if not formatted_value:
                continue
            parsed_date = _parse_sheet_date(formatted_value)
            if parsed_date is None:
                continue

            if parsed_date < today and not _color_equals(_cell_color(cell), COLOR_GREEN):
                result["overdue"].append({"row": index, "col": offset, "date": formatted_value, "values": values})
            elif parsed_date == today:
                result["today"].append({"row": index, "col": offset, "date": formatted_value, "values": values})

    return result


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
    return all(abs(actual.get(key, 0) - expected[key]) < 1e-9 for key in expected)


def _column_letter(number: int) -> str:
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters
