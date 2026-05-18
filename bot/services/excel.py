from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

try:
    import xlwings as xw
except Exception:  # pragma: no cover - depends on local Excel/xlwings installation
    xw = None

from bot.config import config
from bot.locks import excel_lock
from bot.products import ac_boxes
from bot.products.registry import (
    CALCULATOR_FILES,
    CALCULATOR_VARIANTS,
    DELIVERY_CITY_CELLS,
    PARAM_MAP,
    PRODUCT_AC_BOXES,
    PRODUCT_BALCONIES,
    PRODUCT_FLEXIBLE_BORDERS,
    PRODUCT_REECHED_CEILINGS,
    PRODUCT_REECHED_FACADES,
    PRODUCT_SMOKE_PASSAGES,
)
from bot.services import drawing_selector

logger = logging.getLogger(__name__)
DRAWING_PLACEHOLDER_TEXT = "место для чертежа"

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
AC_BOX_KP_EXTRA_INSERT_ROW = 10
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
    _resolve_calculator_path(product_type, params)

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

    calculator_path = _resolve_calculator_path(product_type, params)
    output_path = Path(output_pdf).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    app = xw.App(visible=False, add_book=False)
    app.display_alerts = False
    try:
        workbook = app.books.open(str(calculator_path), update_links=False)
        try:
            _fill_params(workbook, product_type, params)
            _write_order_meta(workbook, product_type, order_meta or {})
            drawing_manifest: dict[str, Any] | None = None
            prepared_drawing, temp_asset = _prepare_drawing_asset(drawing_path)
            try:
                if prepared_drawing:
                    drawing_manifest = _insert_drawing(workbook, prepared_drawing, product_type)
            finally:
                if temp_asset is not None and temp_asset.exists():
                    temp_asset.unlink()
            workbook.sheets["КП"].api.ExportAsFixedFormat(0, str(output_path))
            _write_artifact_manifest(output_path, drawing_manifest)
        finally:
            workbook.api.Close(SaveChanges=False)
    finally:
        app.quit()


def _resolve_calculator_path(product_type: str, params: dict[str, Any] | None = None) -> Path:
    calculator_path = _calculator_local_path(product_type, params)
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


def _calculator_local_path(product_type: str, params: dict[str, Any] | None = None) -> Path:
    filename = _calculator_filename(product_type, params)
    if filename is None:
        raise ValueError(f"Unknown product: {product_type}")
    return (Path(config.CALCULATORS_DIR) / filename).resolve()


def _calculator_filename(product_type: str, params: dict[str, Any] | None = None) -> str | None:
    if product_type == PRODUCT_AC_BOXES and params:
        variant = _ac_box_calculator_variant(params)
        variants = CALCULATOR_VARIANTS.get(product_type, {})
        if variant == "without_extension":
            return variants.get("без_удлинителя") or CALCULATOR_FILES.get(product_type)
        return variants.get("с_удлинителем") or CALCULATOR_FILES.get(product_type)
    if product_type == PRODUCT_FLEXIBLE_BORDERS and params:
        variants = CALCULATOR_VARIANTS.get(product_type, {})
        if params.get("тип_бордюра") == "t_bordure":
            return variants.get("t_bordure") or CALCULATOR_FILES.get(product_type)
        return variants.get("l_bordure") or CALCULATOR_FILES.get(product_type)
    return CALCULATOR_FILES.get(product_type)


def _ac_box_calculator_variant(params: dict[str, Any]) -> ac_boxes.BoxVariant:
    raw_positions = params.get("positions")
    if isinstance(raw_positions, list):
        for raw in raw_positions:
            if isinstance(raw, dict) and raw.get("variant"):
                return ac_boxes.normalize_variant(raw.get("variant"))
    return ac_boxes.normalize_variant(params.get("тип_короба") or params.get("тип"))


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
    local_path = _calculator_local_path(sync_product, params)

    from bot.services import yougile

    return await yougile.sync_calculator_file(local_path, sync_product)


def _fill_params(workbook: Any, product_type: str, params: dict[str, Any]) -> None:
    if product_type == PRODUCT_AC_BOXES:
        _fill_ac_boxes_params(workbook, params)
        return

    mapping = PARAM_MAP[product_type]
    for param_name, value in params.items():
        if param_name not in mapping:
            continue
        sheet_name, cell_name = mapping[param_name]
        workbook.sheets[sheet_name].range(cell_name).value = value


def _fill_ac_boxes_params(workbook: Any, params: dict[str, Any]) -> None:
    raw_positions = params.get("positions")
    if isinstance(raw_positions, list):
        common_cassette_thickness = params.get("толщина_кассеты") or "0.8"
        positions = [
            item
            for item in (
                _position_from_mapping({**raw, "cassette_thickness": raw.get("cassette_thickness") or common_cassette_thickness})
                for raw in raw_positions
                if isinstance(raw, dict)
            )
            if item is not None
        ]
    else:
        position = ac_boxes.build_single_position(params, params.get("количество"))
        positions = [position] if position is not None else []

    split = ac_boxes.split_positions_for_calculation(positions)
    if split.distinct_size_count > 3:
        raise ValueError("AC boxes support at most 3 different sizes in one calculation.")

    for index, position in enumerate(split.calculation_positions):
        cells = ac_boxes.cells_for_variant(position.variant)[index]
        sheet = workbook.sheets["Короба"]
        sheet.range(cells["height"]).value = position.height
        sheet.range(cells["depth"]).value = position.depth
        sheet.range(cells["width"]).value = position.width
        sheet.range(cells["color"]).value = position.color
        sheet.range(cells["quantity"]).value = position.quantity
        sheet.range(cells["cassette_thickness"]).value = position.cassette_thickness
        if position.variant == "without_extension":
            sheet.range(cells["facade_thickness"]).value = "0"
        else:
            sheet.range(cells["facade_thickness"]).value = position.facade_thickness
    _fix_ac_box_kp_empty_names(workbook)
    if split.kp_extra_positions:
        _write_ac_box_extra_kp_rows(workbook, split)


def _position_from_mapping(raw: Any) -> ac_boxes.ACBoxPosition | None:
    if not isinstance(raw, dict):
        return None
    required = ("width", "height", "depth", "color", "quantity")
    if not all(raw.get(key) for key in required):
        return None
    variant = ac_boxes.normalize_variant(raw.get("variant") or raw.get("тип"))
    color = ac_boxes.normalize_color(str(raw["color"])) or str(raw["color"])
    facade = raw.get("facade_thickness")
    cassette = raw.get("cassette_thickness") or "0.8"
    return ac_boxes.ACBoxPosition(
        width=str(raw["width"]),
        height=str(raw["height"]),
        depth=str(raw["depth"]),
        color=color,
        quantity=str(raw["quantity"]),
        variant=variant,
        facade_thickness=str(facade) if facade not in (None, "") else None,
        cassette_thickness=str(cassette).replace(",", "."),
    )


def _write_ac_box_extra_kp_rows(workbook: Any, split: ac_boxes.ACBoxPositionSplit) -> None:
    sheet = workbook.sheets["КП"]
    representatives = list(split.calculation_positions)
    for offset, position in enumerate(split.kp_extra_positions):
        row = AC_BOX_KP_EXTRA_INSERT_ROW + offset
        row_range = sheet.range(f"{row}:{row}")
        if hasattr(row_range, "api") and hasattr(row_range.api, "Insert"):
            row_range.api.Insert()
        representative_index = _matching_ac_box_representative_index(position, representatives)
        if representative_index is None:
            continue
        price_cell = ac_boxes.cells_for_variant(position.variant)[representative_index]["unit_price"]
        sheet.range(f"B{row}").value = _ac_box_kp_name(position.variant)
        sheet.range(f"C{row}").value = position.width
        sheet.range(f"D{row}").value = position.height
        sheet.range(f"E{row}").value = position.depth
        sheet.range(f"F{row}").value = position.color
        sheet.range(f"G{row}").value = position.quantity
        sheet.range(f"H{row}").value = f"=Короба!{price_cell}"
        sheet.range(f"I{row}").value = f"=G{row}*H{row}"


def _matching_ac_box_representative_index(
    position: ac_boxes.ACBoxPosition,
    representatives: list[ac_boxes.ACBoxPosition],
) -> int | None:
    position_key = ac_boxes.position_size_key(position)
    for index, representative in enumerate(representatives):
        if ac_boxes.position_size_key(representative) == position_key:
            return index
    return None


def _ac_box_kp_name(variant: ac_boxes.BoxVariant) -> str:
    if variant == "without_extension":
        return "КОРОБ КОНДИЦИОНЕРА БЕЗ УДЛИНИТЕЛЯ"
    return "КОРОБ КОНДИЦИОНЕРА С УДЛИНИТЕЛЕМ"


def _fix_ac_box_kp_empty_names(workbook: Any) -> None:
    sheet = workbook.sheets["КП"]
    for row in (28, 29):
        sheet.range(f"B{row}").value = f'=IF($G${row}<=0, "-", B27)'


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


def _insert_drawing(workbook: Any, drawing_path: str, product_type: str | None = None) -> dict[str, Any]:
    sheet = workbook.sheets["КП"]
    anchor = _find_drawing_anchor(sheet, product_type)
    if anchor is None:
        logger.warning("Skipping drawing insertion: workbook has no drawing placeholder")
        return {
            "inserted": False,
            "reason": "drawing_anchor_missing",
            "drawing_path": drawing_path,
            "product_type": product_type,
        }
    placement = _fit_drawing_to_anchor(drawing_path, anchor)
    image_size = _drawing_image_size(drawing_path)
    sheet.pictures.add(
        drawing_path,
        left=placement["left"],
        top=placement["top"],
        width=placement["width"],
        height=placement["height"],
    )
    return {
        "inserted": True,
        "drawing_path": drawing_path,
        "product_type": product_type,
        "placement": placement,
        "image_size": image_size,
        "image_aspect_ratio": (image_size[0] / image_size[1]) if image_size and image_size[1] else None,
        "placement_aspect_ratio": (
            placement["width"] / placement["height"] if placement["height"] else None
        ),
        "anchor": {
            "left": float(anchor.left),
            "top": float(anchor.top),
            "width": float(anchor.width),
            "height": float(anchor.height),
        },
        "forbidden_zones": _drawing_forbidden_zones(sheet),
    }


def _drawing_forbidden_zones(sheet: Any) -> list[dict[str, float]]:
    zones: list[dict[str, float]] = []
    for range_name in ("ВАЖНЫЙ_КОНТЕНТ_КП", "ТАБЛИЦА_КП", "OFFER_CONTENT_ZONE"):
        try:
            zone = sheet.range(range_name)
        except Exception:
            continue
        zones.append(
            {
                "name": range_name,
                "left": float(zone.left),
                "top": float(zone.top),
                "width": float(zone.width),
                "height": float(zone.height),
            }
        )
    return zones


def _find_drawing_anchor(sheet: Any, product_type: str | None = None) -> Any | None:
    try:
        return sheet.range("МЕСТО_ЧЕРТЕЖА")
    except Exception:
        logger.debug("Workbook has no named range 'МЕСТО_ЧЕРТЕЖА'; searching placeholder text")

    used_range = getattr(sheet, "used_range", None)
    if used_range is None:
        return None

    max_row = int(used_range.last_cell.row)
    max_col = int(used_range.last_cell.column)
    for row in range(1, max_row + 1):
        for col in range(1, max_col + 1):
            cell = sheet.range((row, col))
            value = cell.value
            if isinstance(value, str) and DRAWING_PLACEHOLDER_TEXT in value.lower():
                return getattr(cell, "merge_area", cell)
    if product_type in {PRODUCT_BALCONIES, PRODUCT_SMOKE_PASSAGES}:
        try:
            return sheet.range("F26:I55")
        except Exception:
            logger.debug("Could not use balcony drawing fallback range", exc_info=True)
    return None


def _fit_drawing_to_anchor(drawing_path: str, anchor: Any, padding: float = 12.0) -> dict[str, float]:
    left = float(anchor.left) + padding
    top = float(anchor.top) + padding
    max_width = max(float(anchor.width) - padding * 2, 1.0)
    max_height = max(float(anchor.height) - padding * 2, 1.0)
    image_size = _drawing_image_size(drawing_path)
    if image_size is None:
        return {"left": left, "top": top, "width": max_width, "height": max_height}

    image_width, image_height = image_size
    if image_width <= 0 or image_height <= 0:
        return {"left": left, "top": top, "width": max_width, "height": max_height}

    scale = min(max_width / image_width, max_height / image_height)
    width = image_width * scale
    height = image_height * scale
    return {
        "left": left + (max_width - width) / 2,
        "top": top + (max_height - height) / 2,
        "width": width,
        "height": height,
    }


def _artifact_manifest_path(output_pdf: str | Path) -> Path:
    return Path(output_pdf).with_suffix(".artifacts.json")


def _write_artifact_manifest(output_pdf: str | Path, drawing_manifest: dict[str, Any] | None) -> None:
    if drawing_manifest is None:
        return
    manifest_path = _artifact_manifest_path(output_pdf)
    manifest_path.write_text(
        json.dumps({"drawing_excel_placement": drawing_manifest}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _drawing_image_size(drawing_path: str) -> tuple[int, int] | None:
    try:
        from PIL import Image

        with Image.open(drawing_path) as image:
            return image.size
    except Exception:
        logger.warning("Could not read drawing image size; using full placeholder area", exc_info=True)
        return None


def _prepare_drawing_asset(drawing_path: str | None) -> tuple[str | None, Path | None]:
    if not drawing_path:
        return None, None

    selection = drawing_selector.select_drawing(drawing_path, "Excel")
    if selection.fallback_needed or not selection.selected_image_path:
        raise ValueError(selection.reason)
    temp_asset = Path(selection.selected_image_path) if selection.temp_asset else None
    return selection.selected_image_path, temp_asset


def _kill_excel() -> None:
    subprocess.run(
        ["taskkill", "/f", "/im", "excel.exe"],
        check=False,
        capture_output=True,
        text=True,
    )
