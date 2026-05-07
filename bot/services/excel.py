from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

try:
    import xlwings as xw
except Exception:  # pragma: no cover - depends on local Excel/xlwings installation
    xw = None

try:
    import fitz
except Exception:  # pragma: no cover - depends on local PyMuPDF installation
    fitz = None

from bot.config import config
from bot.locks import excel_lock
from bot.products.registry import (
    CALCULATOR_FILES,
    DELIVERY_CITY_CELLS,
    PARAM_MAP,
    PRODUCT_AC_BOXES,
    PRODUCT_BALCONIES,
    PRODUCT_REECHED_CEILINGS,
    PRODUCT_REECHED_FACADES,
    PRODUCT_SMOKE_PASSAGES,
)

ORDER_META_CELLS: dict[str, tuple[str, str, str]] = {
    "client_name": ("КП", "B9", "C9"),
    "client_phone": ("КП", "B10", "C10"),
}

ORDER_META_LABELS: dict[str, str] = {
    "client_name": "Клиент:",
    "client_phone": "Телефон:",
}

TITLE_CELL = ("КП", "A6")
TERMS_DELIVERY_FALLBACK_ROW = 70
EXCEL_COM_PREFLIGHT_TIMEOUT_SECONDS = 15
@dataclass(frozen=True)
class ExcelAvailability:
    available: bool
    error_type: str | None = None
    message: str | None = None
    calculator_path: Path | None = None


def check_excel_available(product_config: Any) -> ExcelAvailability:
    product_type = _product_type_from_config(product_config)
    try:
        calculator_path = _resolve_calculator_path(product_type)
    except ValueError as exc:
        return ExcelAvailability(False, "excel_unknown_product", str(exc))
    except FileNotFoundError as exc:
        return ExcelAvailability(False, "excel_calculator_missing", str(exc))

    lock_error = _calculator_lock_error(calculator_path)
    if lock_error is not None:
        return ExcelAvailability(False, "excel_calculator_locked", lock_error, calculator_path)

    if xw is None:
        return ExcelAvailability(
            False,
            "excel_com_unavailable",
            "xlwings is unavailable. Install xlwings and Excel to use this service.",
            calculator_path,
        )

    com_error = _excel_com_error()
    if com_error is not None:
        return ExcelAvailability(False, "excel_com_unavailable", com_error, calculator_path)

    return ExcelAvailability(True, calculator_path=calculator_path)


async def fill_and_export(
    product_type: str,
    params: dict[str, Any],
    drawing_path: str | None,
    output_pdf: str,
    order_meta: dict[str, Any] | None = None,
) -> None:
    await _sync_calculator(product_type, params)
    _resolve_calculator_path(product_type)

    async with excel_lock:
        loop = asyncio.get_running_loop()
        task = loop.run_in_executor(
            None,
            partial(_fill_sync, product_type, params, drawing_path, output_pdf, order_meta),
        )
        try:
            await asyncio.wait_for(task, timeout=90)
        except asyncio.TimeoutError:
            _kill_excel()
            raise


def _fill_sync(
    product_type: str,
    params: dict[str, Any],
    drawing_path: str | None,
    output_pdf: str,
    order_meta: dict[str, Any] | None = None,
) -> None:
    if xw is None:
        raise RuntimeError("xlwings is unavailable. Install xlwings and Excel to use this service.")

    calculator_path = _resolve_calculator_path(product_type)
    output_path = Path(output_pdf).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    app = xw.App(visible=False, add_book=False)
    app.display_alerts = False
    try:
        workbook = app.books.open(str(calculator_path), update_links=False)
        try:
            _fill_params(workbook, product_type, params)
            _write_order_meta(workbook, product_type, order_meta or {})
            prepared_drawing, temp_asset = _prepare_drawing_asset(drawing_path)
            try:
                if prepared_drawing:
                    _insert_drawing(workbook, prepared_drawing)
            finally:
                if temp_asset is not None and temp_asset.exists():
                    temp_asset.unlink()
            workbook.sheets["КП"].api.ExportAsFixedFormat(0, str(output_path))
        finally:
            workbook.api.Close(SaveChanges=False)
    finally:
        app.quit()


def _resolve_calculator_path(product_type: str) -> Path:
    calculator_path = _calculator_local_path(product_type)
    if not calculator_path.exists():
        raise FileNotFoundError(f"Calculator file not found: {calculator_path}")
    return calculator_path


def _product_type_from_config(product_config: Any) -> str:
    if isinstance(product_config, str):
        return product_config
    for attr in ("display_name", "product_type", "product_id"):
        value = getattr(product_config, attr, None)
        if isinstance(value, str) and value:
            return value
    raise ValueError(f"Unknown product config: {product_config!r}")


def _calculator_lock_error(calculator_path: Path) -> str | None:
    try:
        with calculator_path.open("r+b"):
            return None
    except PermissionError:
        return f"Calculator file is locked or unavailable for writing: {calculator_path}"


def _excel_com_error() -> str | None:
    if getattr(xw, "__name__", None) == "xlwings":
        return _excel_com_error_in_subprocess()
    return _excel_com_error_direct()


def _excel_com_error_direct() -> str | None:
    app = None
    try:
        app = xw.App(visible=False, add_book=False)
        return None
    except Exception as exc:  # pragma: no cover - depends on local Excel COM state
        return f"Excel COM is unavailable: {exc}"
    finally:
        if app is not None:
            app.quit()


def _excel_com_error_in_subprocess() -> str | None:
    script = (
        "import xlwings as xw\n"
        "app = None\n"
        "try:\n"
        "    app = xw.App(visible=False, add_book=False)\n"
        "finally:\n"
        "    if app is not None:\n"
        "        app.quit()\n"
    )
    try:
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=False,
            capture_output=True,
            text=True,
            timeout=EXCEL_COM_PREFLIGHT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return (
            "Excel COM preflight timed out after "
            f"{EXCEL_COM_PREFLIGHT_TIMEOUT_SECONDS}s"
        )
    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout or "").strip()
        return f"Excel COM is unavailable: {message or f'exit code {completed.returncode}'}"
    return None


def _calculator_local_path(product_type: str) -> Path:
    filename = CALCULATOR_FILES.get(product_type)
    if filename is None:
        raise ValueError(f"Unknown product: {product_type}")
    return (Path(config.CALCULATORS_DIR) / filename).resolve()


def _resolve_calculator_sync_product(product_type: str, params: dict[str, Any]) -> str:
    if product_type != PRODUCT_BALCONIES:
        return product_type

    length_value = params.get("длина")
    length_mm = _parse_dimension_mm(length_value)
    if length_mm is not None and length_mm > 4000:
        return PRODUCT_SMOKE_PASSAGES
    return product_type


def _parse_dimension_mm(value: Any) -> int | None:
    if value in (None, ""):
        return None
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    if not digits:
        return None
    return int(digits)


async def _sync_calculator(product_type: str, params: dict[str, Any]) -> dict[str, Any]:
    sync_product = _resolve_calculator_sync_product(product_type, params)
    local_path = _calculator_local_path(sync_product)

    from bot.services import yougile

    return await yougile.sync_calculator_file(local_path, sync_product)


def _fill_params(workbook: Any, product_type: str, params: dict[str, Any]) -> None:
    mapping = PARAM_MAP[product_type]
    for param_name, value in params.items():
        if param_name not in mapping:
            continue
        sheet_name, cell_name = mapping[param_name]
        workbook.sheets[sheet_name].range(cell_name).value = value


def _write_order_meta(workbook: Any, product_type: str, order_meta: dict[str, Any]) -> None:
    if not order_meta:
        return

    _write_delivery_city(workbook, product_type, order_meta)
    _write_title_and_delivery(workbook, order_meta)

    for key, value in order_meta.items():
        if key not in ORDER_META_CELLS or value in (None, ""):
            continue
        sheet_name, label_cell, value_cell = ORDER_META_CELLS[key]
        sheet = workbook.sheets[sheet_name]
        sheet.range(label_cell).value = ORDER_META_LABELS[key]
        sheet.range(value_cell).value = value


def _write_delivery_city(workbook: Any, product_type: str, order_meta: dict[str, Any]) -> None:
    delivery_city = order_meta.get("delivery_city")
    target = DELIVERY_CITY_CELLS.get(product_type)
    if not delivery_city or target is None:
        return

    sheet_name, cell_name = target
    workbook.sheets[sheet_name].range(cell_name).value = delivery_city


def _write_title_and_delivery(workbook: Any, order_meta: dict[str, Any]) -> None:
    sheet = workbook.sheets[TITLE_CELL[0]]

    object_name = order_meta.get("object_name")
    if object_name:
        title_cell = sheet.range(TITLE_CELL[1])
        title_cell.value = f'Коммерческое предложение. Объект "{object_name}"'

    delivery_date = order_meta.get("delivery_date")
    if delivery_date:
        terms_row = _find_delivery_terms_row(sheet)
        sheet.range(f"A{terms_row}").value = 11
        sheet.range(f"B{terms_row}").value = (
            f"Желаемая дата поставки на объект: {delivery_date}"
        )


def _find_delivery_terms_row(sheet: Any) -> int:
    for row in range(1, 121):
        number_value = sheet.range(f"A{row}").value
        text_value = sheet.range(f"B{row}").value
        if _is_terms_storage_row(number_value, text_value):
            return _first_row_after_storage_block(sheet, row)
    return TERMS_DELIVERY_FALLBACK_ROW


def _is_terms_storage_row(number_value: Any, text_value: Any) -> bool:
    try:
        number = int(number_value)
    except (TypeError, ValueError):
        return False
    return number == 10 and isinstance(text_value, str) and "Хранение:" in text_value


def _first_row_after_storage_block(sheet: Any, storage_row: int) -> int:
    row = storage_row + 1
    for _ in range(8):
        number_value = sheet.range(f"A{row}").value
        text_value = sheet.range(f"B{row}").value
        if number_value in (None, "") and text_value not in (None, ""):
            row += 1
            continue
        return row
    return row


def _insert_drawing(workbook: Any, drawing_path: str) -> None:
    sheet = workbook.sheets["КП"]
    anchor = sheet.range("МЕСТО_ЧЕРТЕЖА")
    sheet.pictures.add(
        drawing_path,
        left=anchor.left,
        top=anchor.top,
        width=anchor.width,
        height=anchor.height,
    )


def _prepare_drawing_asset(drawing_path: str | None) -> tuple[str | None, Path | None]:
    if not drawing_path:
        return None, None

    source = Path(drawing_path)
    if source.suffix.lower() != ".pdf":
        return str(source), None
    return _render_pdf_first_page(source)


def _render_pdf_first_page(pdf_path: Path) -> tuple[str, Path]:
    if fitz is None:
        raise RuntimeError("PyMuPDF is unavailable. Install PyMuPDF to use PDF drawings.")

    with fitz.open(pdf_path) as doc:
        if doc.page_count == 0:
            raise ValueError(f"PDF drawing has no pages: {pdf_path}")
        page = doc.load_page(0)
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        temp_path = Path(tmp.name)
    pix.save(temp_path)
    return str(temp_path), temp_path


def _kill_excel() -> None:
    subprocess.run(
        ["taskkill", "/f", "/im", "excel.exe"],
        check=False,
        capture_output=True,
        text=True,
    )
