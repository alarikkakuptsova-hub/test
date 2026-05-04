from __future__ import annotations

import asyncio
import subprocess
from functools import partial
from pathlib import Path
from typing import Any

try:
    import xlwings as xw
except Exception:  # pragma: no cover - depends on local Excel/xlwings installation
    xw = None

from bot.config import config
from bot.locks import excel_lock
from bot.services.llm import (
    PRODUCT_AC_BOXES,
    PRODUCT_BALCONIES,
    PRODUCT_REECHED_CEILINGS,
    PRODUCT_REECHED_FACADES,
    PRODUCT_SMOKE_PASSAGES,
    PARAM_MAP,
)

CALCULATOR_FILES: dict[str, str] = {
    PRODUCT_BALCONIES: "Калькуляция_балконные_ограждения_+ЧМ+_КП_новое 2026.xlsx",
    PRODUCT_SMOKE_PASSAGES: "Калькуляция_Незадымляемых  переходов +ЧМ+_КП_новое 2026 СТАНДАРТ.xlsx",
    PRODUCT_REECHED_CEILINGS: "КАЛЬКУЛЯТОР потолки с рейкой Т-профиль РОЗНИЦА + КП АВтомат для клиентов тираж V5 Редактируемый.xlsx",
    PRODUCT_REECHED_FACADES: "КАЛЬКУЛЯТОР фасады с рейкой Т-профиль РОЗНИЦА + КП АВтомат для клиентов тираж v3.xlsx",
    PRODUCT_AC_BOXES: "Калькуляция короба кондиционеров +КП автомат с удлинителем.xlsx",
}


async def fill_and_export(
    product_type: str,
    params: dict[str, Any],
    drawing_path: str | None,
    output_pdf: str,
) -> None:
    _resolve_calculator_path(product_type)

    async with excel_lock:
        loop = asyncio.get_running_loop()
        task = loop.run_in_executor(
            None,
            partial(_fill_sync, product_type, params, drawing_path, output_pdf),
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
            if drawing_path:
                _insert_drawing(workbook, drawing_path)
            workbook.sheets["КП"].api.ExportAsFixedFormat(0, str(output_path))
        finally:
            workbook.api.Close(SaveChanges=False)
    finally:
        app.quit()


def _resolve_calculator_path(product_type: str) -> Path:
    filename = CALCULATOR_FILES.get(product_type)
    if filename is None:
        raise ValueError(f"Unknown product: {product_type}")

    calculator_path = (Path(config.CALCULATORS_DIR) / filename).resolve()
    if not calculator_path.exists():
        raise FileNotFoundError(f"Calculator file not found: {calculator_path}")
    return calculator_path


def _fill_params(workbook: Any, product_type: str, params: dict[str, Any]) -> None:
    mapping = PARAM_MAP[product_type]
    for param_name, value in params.items():
        if param_name not in mapping:
            continue
        sheet_name, cell_name = mapping[param_name]
        workbook.sheets[sheet_name].range(cell_name).value = value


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


def _kill_excel() -> None:
    subprocess.run(
        ["taskkill", "/f", "/im", "excel.exe"],
        check=False,
        capture_output=True,
        text=True,
    )
