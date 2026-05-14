import asyncio
from pathlib import Path

import pytest
import subprocess

from bot.services import excel


class DummyRange:
    def __init__(self):
        self.value = None
        self.left = 1
        self.top = 2
        self.width = 300
        self.height = 200
        self.merge_area = self


class DummyLastCell:
    row = 60
    column = 10


class DummyUsedRange:
    last_cell = DummyLastCell()


class DummyPictures:
    def __init__(self):
        self.added = []

    def add(self, path, **kwargs):
        self.added.append((path, kwargs))


class DummySheet:
    def __init__(self):
        self.cells = {}
        self.tuple_cells = {}
        self.pictures = DummyPictures()
        self.used_range = DummyUsedRange()

    def range(self, cell_name):
        if isinstance(cell_name, tuple):
            self.tuple_cells.setdefault(cell_name, DummyRange())
            return self.tuple_cells[cell_name]
        self.cells.setdefault(cell_name, DummyRange())
        return self.cells[cell_name]


class DummyWorkbook:
    def __init__(self):
        self.sheets = {
            'Балконы': DummySheet(),
            'ЧМ': DummySheet(),
            'КП': DummySheet(),
            'Потолки': DummySheet(),
            'Фасады': DummySheet(),
            'Короба': DummySheet(),
        }


class DummyPixmap:
    def __init__(self):
        self.saved_to = None

    def save(self, target):
        Path(target).write_bytes(b"png")
        self.saved_to = target


class DummyPage:
    def get_pixmap(self, matrix=None, alpha=False):
        return DummyPixmap()


class DummyDoc:
    page_count = 1

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def load_page(self, index):
        return DummyPage()


def test_fill_and_export_uses_known_calculator_file(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))
    filename = excel.CALCULATOR_FILES[excel.PRODUCT_BALCONIES]
    calculator = calculators_dir / filename
    calculator.write_text('stub', encoding='utf-8')

    resolved = excel._resolve_calculator_path(excel.PRODUCT_BALCONIES)

    assert resolved == calculator.resolve()


def test_resolve_calculator_path_uses_ac_box_without_extension_variant(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators-ac-variant')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))
    filename = excel.CALCULATOR_VARIANTS[excel.PRODUCT_AC_BOXES]['без_удлинителя']
    calculator = calculators_dir / filename
    calculator.write_text('stub', encoding='utf-8')

    resolved = excel._resolve_calculator_path(
        excel.PRODUCT_AC_BOXES,
        {'тип_короба': 'without_extension'},
    )

    assert resolved == calculator.resolve()


def test_resolve_calculator_path_uses_ac_box_position_variant(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators-ac-position-variant')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))
    filename = excel.CALCULATOR_VARIANTS[excel.PRODUCT_AC_BOXES]['с_удлинителем']
    calculator = calculators_dir / filename
    calculator.write_text('stub', encoding='utf-8')

    resolved = excel._resolve_calculator_path(
        excel.PRODUCT_AC_BOXES,
        {'positions': [{'variant': 'with_extension'}]},
    )

    assert resolved == calculator.resolve()


def test_resolve_calculator_sync_product_routes_long_balcony_to_smoke_passages():
    resolved = excel._resolve_calculator_sync_product(
        excel.PRODUCT_BALCONIES,
        {"длина": "4500"},
    )

    assert resolved == excel.PRODUCT_SMOKE_PASSAGES


def test_fill_and_export_raises_for_unknown_product(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))

    with pytest.raises(ValueError, match='Unknown product'):
        excel._resolve_calculator_path('unknown-product')


def test_check_excel_available_reports_missing_calculator(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators-missing')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))

    result = excel.check_excel_available(excel.PRODUCT_BALCONIES)

    assert result.available is False
    assert result.error_type == "excel_calculator_missing"


def test_check_excel_available_reports_missing_xlwings_after_file_check(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators-preflight')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))
    calculator = calculators_dir / excel.CALCULATOR_FILES[excel.PRODUCT_BALCONIES]
    calculator.write_text('stub', encoding='utf-8')
    monkeypatch.setattr(excel, 'xw', None)

    result = excel.check_excel_available(excel.PRODUCT_BALCONIES)

    assert result.available is False
    assert result.error_type == "excel_com_unavailable"
    assert result.calculator_path == calculator.resolve()


def test_check_excel_available_accepts_future_product_config_shape(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators-product-config')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))
    calculator = calculators_dir / excel.CALCULATOR_FILES[excel.PRODUCT_BALCONIES]
    calculator.write_text('stub', encoding='utf-8')

    class FakeXlwings:
        class App:
            def __init__(self, visible=False, add_book=False):
                self.visible = visible
                self.add_book = add_book

            def quit(self):
                return None

    monkeypatch.setattr(excel, 'xw', FakeXlwings)
    product_config = type("ProductConfig", (), {"display_name": excel.PRODUCT_BALCONIES})()

    result = excel.check_excel_available(product_config)

    assert result.available is True
    assert result.calculator_path == calculator.resolve()


def test_check_excel_available_reports_com_failure(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators-com-fail')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))
    calculator = calculators_dir / excel.CALCULATOR_FILES[excel.PRODUCT_BALCONIES]
    calculator.write_text('stub', encoding='utf-8')

    class BrokenXlwings:
        class App:
            def __init__(self, visible=False, add_book=False):
                raise RuntimeError("COM down")

    monkeypatch.setattr(excel, 'xw', BrokenXlwings)

    result = excel.check_excel_available(excel.PRODUCT_BALCONIES)

    assert result.available is False
    assert result.error_type == "excel_com_unavailable"
    assert "COM down" in str(result.message)


def test_excel_com_preflight_timeout_is_categorized(monkeypatch):
    def timeout_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], timeout=15)

    monkeypatch.setattr(excel.subprocess, "run", timeout_run)

    result = excel._excel_com_error_in_subprocess()

    assert "timed out" in str(result)


def test_fill_params_uses_balcony_cells():
    workbook = DummyWorkbook()

    excel._fill_params(
        workbook,
        excel.PRODUCT_BALCONIES,
        {
            'длина': '2000',
            'высота_общая': '1250',
            'цвет': '9005',
            'количество': '5',
        },
    )

    balcony = workbook.sheets['Балконы'].cells
    assert balcony['C4'].value == '2000'
    assert balcony['C5'].value == '1250'
    assert balcony['C10'].value == '9005'
    assert balcony['C15'].value == '5'


def test_fill_params_uses_smoke_passage_cells():
    workbook = DummyWorkbook()

    excel._fill_params(
        workbook,
        excel.PRODUCT_SMOKE_PASSAGES,
        {
            'длина': '4500',
            'высота_общая': '1250',
            'цвет': '9005',
            'количество': '2',
        },
    )

    smoke = workbook.sheets['Балконы'].cells
    assert smoke['C4'].value == '4500'
    assert smoke['C5'].value == '1250'
    assert smoke['C13'].value == '9005'
    assert smoke['C17'].value == '2'


def test_fill_params_uses_ac_box_without_extension_blocks():
    workbook = DummyWorkbook()

    excel._fill_params(
        workbook,
        excel.PRODUCT_AC_BOXES,
        {
            "positions": [
                {
                    "variant": "without_extension",
                    "width": "900",
                    "height": "600",
                    "depth": "550",
                    "color": "графит",
                    "quantity": "20",
                },
                {
                    "variant": "without_extension",
                    "width": "800",
                    "height": "500",
                    "depth": "450",
                    "color": "белый",
                    "quantity": "5",
                },
            ]
        },
    )

    boxes = workbook.sheets["Короба"].cells
    assert boxes["C3"].value == "600"
    assert boxes["C4"].value == "550"
    assert boxes["C5"].value == "900"
    assert boxes["C6"].value == "0"
    assert boxes["C8"].value == "0.8"
    assert boxes["C11"].value == "7024"
    assert boxes["C14"].value == "20"
    assert boxes["C35"].value == "500"
    assert boxes["C36"].value == "450"
    assert boxes["C37"].value == "800"
    assert boxes["C38"].value == "0"
    assert boxes["C40"].value == "0.8"
    assert boxes["C43"].value == "9003"
    assert boxes["C46"].value == "5"
    assert workbook.sheets["КП"].cells["B28"].value == '=IF($G$28<=0, "-", B27)'
    assert workbook.sheets["КП"].cells["B29"].value == '=IF($G$29<=0, "-", B27)'


def test_fill_params_uses_ac_box_with_extension_blocks():
    workbook = DummyWorkbook()

    excel._fill_params(
        workbook,
        excel.PRODUCT_AC_BOXES,
        {
            "positions": [
                {
                    "variant": "with_extension",
                    "width": "1000",
                    "height": "700",
                    "depth": "600",
                    "facade_thickness": "300",
                    "cassette_thickness": "1.0",
                    "color": "RAL 9005",
                    "quantity": "12",
                },
                {
                    "variant": "with_extension",
                    "width": "900",
                    "height": "600",
                    "depth": "550",
                    "facade_thickness": "250",
                    "color": "шоколад",
                    "quantity": "7",
                },
            ]
        },
    )

    boxes = workbook.sheets["Короба"].cells
    assert boxes["C3"].value == "700"
    assert boxes["C4"].value == "600"
    assert boxes["C5"].value == "1000"
    assert boxes["C6"].value == "300"
    assert boxes["C8"].value == "1.0"
    assert boxes["C11"].value == "9005"
    assert boxes["C14"].value == "12"
    assert boxes["C36"].value == "600"
    assert boxes["C37"].value == "550"
    assert boxes["C38"].value == "900"
    assert boxes["C39"].value == "250"
    assert boxes["C41"].value == "0.8"
    assert boxes["C44"].value == "8017"
    assert boxes["C47"].value == "7"


def test_fill_params_writes_extra_kp_rows_for_more_than_three_colors_same_size():
    workbook = DummyWorkbook()

    excel._fill_params(
        workbook,
        excel.PRODUCT_AC_BOXES,
        {
            "positions": [
                {
                    "variant": "without_extension",
                    "width": "900",
                    "height": "600",
                    "depth": "550",
                    "color": color,
                    "quantity": quantity,
                }
                for color, quantity in (("7024", "10"), ("9003", "5"), ("8017", "3"), ("9005", "2"))
            ]
        },
    )

    boxes = workbook.sheets["Короба"].cells
    kp = workbook.sheets["КП"].cells
    assert boxes["C3"].value == "600"
    assert boxes["C4"].value == "550"
    assert boxes["C5"].value == "900"
    assert boxes["C11"].value == "7024"
    assert "C35" not in boxes
    assert kp["B10"].value == "КОРОБ КОНДИЦИОНЕРА БЕЗ УДЛИНИТЕЛЯ"
    assert kp["F10"].value == "9003"
    assert kp["G10"].value == "5"
    assert kp["H10"].value == "=Короба!C13"
    assert kp["I10"].value == "=G10*H10"
    assert kp["F12"].value == "9005"


def test_write_order_meta_populates_kp_sheet():
    workbook = DummyWorkbook()

    excel._write_order_meta(
        workbook,
        excel.PRODUCT_BALCONIES,
        {
            'object_name': 'ЖК Тест',
            'client_name': 'ООО Ромашка',
            'client_phone': '+79990000000',
            'delivery_date': '20.05.2026',
            'delivery_city': 'Хабаровск',
        },
    )

    kp = workbook.sheets['КП'].cells
    balcony = workbook.sheets['Балконы'].cells
    assert balcony['B1'].value == 'Хабаровск'
    assert kp['A6'].value == 'Коммерческое предложение. Объект "ЖК Тест"'
    assert kp['B9'].value == 'Клиент:'
    assert kp['C9'].value == 'ООО Ромашка'
    assert kp['A70'].value == 11
    assert kp['B70'].value == 'Желаемая дата поставки на объект: 20.05.2026'


def test_write_order_meta_places_delivery_date_after_terms_item_10():
    workbook = DummyWorkbook()
    kp = workbook.sheets['КП'].cells
    kp['A63'] = DummyRange()
    kp['B63'] = DummyRange()
    kp['B64'] = DummyRange()
    kp['B65'] = DummyRange()
    kp['A63'].value = 10
    kp['B63'].value = 'Хранение: предельный срок хранения продукции на сладе Исполнителя составляет'
    kp['B64'].value = 'три рабочих дня с момента уведомления Исполнителем Заказчика о готовности Продукции.'
    kp['B65'].value = 'С четвёртого рабочего дня хранение является платным, и составляет 1500 руб./день.'

    excel._write_order_meta(
        workbook,
        excel.PRODUCT_BALCONIES,
        {
            'delivery_date': '20.05.2026',
        },
    )

    assert kp['A66'].value == 11
    assert kp['B66'].value == 'Желаемая дата поставки на объект: 20.05.2026'


def test_write_order_meta_populates_smoke_passage_city():
    workbook = DummyWorkbook()

    excel._write_order_meta(
        workbook,
        excel.PRODUCT_SMOKE_PASSAGES,
        {
            'delivery_city': 'Владивосток',
        },
    )

    assert workbook.sheets['Балконы'].cells['D1'].value == 'Владивосток'


@pytest.mark.asyncio
async def test_fill_and_export_kills_excel_on_timeout(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))
    filename = excel.CALCULATOR_FILES[excel.PRODUCT_BALCONIES]
    (calculators_dir / filename).write_text('stub', encoding='utf-8')

    async def fake_wait_for(awaitable, timeout):
        await awaitable
        raise asyncio.TimeoutError

    class DummyLoop:
        def run_in_executor(self, executor, func):
            async def _runner():
                return None

            return _runner()

    killed = []

    monkeypatch.setattr(excel.asyncio, 'get_running_loop', lambda: DummyLoop())
    monkeypatch.setattr(excel.asyncio, 'wait_for', fake_wait_for)
    monkeypatch.setattr(excel, '_kill_excel', lambda: killed.append(True))
    async def fake_sync(product_type, params):
        return {"updated": False}
    monkeypatch.setattr(excel, '_sync_calculator', fake_sync)

    with pytest.raises(asyncio.TimeoutError):
        await excel.fill_and_export(
            excel.PRODUCT_BALCONIES,
            {},
            None,
            str(Path('tests_artifacts/output.pdf')),
        )

    assert killed == [True]


def test_prepare_drawing_asset_returns_original_for_image():
    prepared, temp_asset = excel._prepare_drawing_asset("data/temp/drawing.jpg")

    assert Path(prepared) == Path("data/temp/drawing.jpg")
    assert temp_asset is None


def test_prepare_drawing_asset_renders_pdf(monkeypatch):
    monkeypatch.setattr(
        excel.drawing_selector,
        "fitz",
        type("FakeFitz", (), {"open": lambda path: DummyDoc(), "Matrix": lambda x, y: (x, y)}),
    )
    pdf_path = Path("tests_artifacts") / "drawing.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.write_bytes(b"%PDF-1.4 test")

    prepared, temp_asset = excel._prepare_drawing_asset(str(pdf_path))

    assert prepared.endswith(".png")
    assert temp_asset is not None and temp_asset.exists()
    temp_asset.unlink()
    pdf_path.unlink()


def test_insert_drawing_falls_back_to_placeholder_text(caplog):
    class SheetWithoutDrawingRange(DummySheet):
        def range(self, cell_name):
            if cell_name == "МЕСТО_ЧЕРТЕЖА":
                raise RuntimeError("name not found")
            return super().range(cell_name)

    workbook = DummyWorkbook()
    workbook.sheets["КП"] = SheetWithoutDrawingRange()
    placeholder = workbook.sheets["КП"].range((35, 6))
    placeholder.value = "место для чертежа"
    placeholder.left = 10
    placeholder.top = 20
    placeholder.width = 400
    placeholder.height = 500
    placeholder.merge_area = placeholder

    excel._insert_drawing(workbook, "data/temp/drawing.jpg")

    assert workbook.sheets["КП"].pictures.added == [
        (
                "data/temp/drawing.jpg",
                {
                    "left": 22.0,
                    "top": 32.0,
                    "width": 376.0,
                    "height": 476.0,
                },
            )
        ]
    assert "no drawing placeholder" not in caplog.text


def test_insert_drawing_skips_when_no_range_or_placeholder(caplog):
    class SheetWithoutDrawingRange(DummySheet):
        def range(self, cell_name):
            if cell_name == "МЕСТО_ЧЕРТЕЖА":
                raise RuntimeError("name not found")
            return super().range(cell_name)

    workbook = DummyWorkbook()
    workbook.sheets["КП"] = SheetWithoutDrawingRange()

    excel._insert_drawing(workbook, "data/temp/drawing.jpg")

    assert workbook.sheets["КП"].pictures.added == []
    assert "no drawing placeholder" in caplog.text


def test_insert_drawing_uses_balcony_fallback_area_when_no_placeholder(caplog):
    class SheetWithoutDrawingRange(DummySheet):
        def range(self, cell_name):
            if cell_name == "МЕСТО_ЧЕРТЕЖА":
                raise RuntimeError("name not found")
            return super().range(cell_name)

    workbook = DummyWorkbook()
    workbook.sheets["КП"] = SheetWithoutDrawingRange()
    anchor = workbook.sheets["КП"].range("F26:I55")
    anchor.left = 500
    anchor.top = 250
    anchor.width = 360
    anchor.height = 260

    excel._insert_drawing(workbook, "data/temp/drawing.jpg", excel.PRODUCT_BALCONIES)

    assert workbook.sheets["КП"].pictures.added == [
        (
            "data/temp/drawing.jpg",
            {
                "left": 512.0,
                "top": 262.0,
                "width": 336.0,
                "height": 236.0,
            },
        )
    ]
    assert "no drawing placeholder" not in caplog.text


def test_insert_drawing_uses_named_range_when_present():
    workbook = DummyWorkbook()
    content_zone = workbook.sheets["КП"].range("ВАЖНЫЙ_КОНТЕНТ_КП")
    content_zone.left = 40
    content_zone.top = 50
    content_zone.width = 100
    content_zone.height = 80

    manifest = excel._insert_drawing(workbook, "data/temp/drawing.jpg")

    assert workbook.sheets["КП"].pictures.added == [
        (
            "data/temp/drawing.jpg",
            {
                "left": 13.0,
                "top": 14.0,
                "width": 276.0,
                "height": 176.0,
            },
        )
    ]
    assert manifest["inserted"] is True
    assert manifest["placement"] == {
        "left": 13.0,
        "top": 14.0,
        "width": 276.0,
        "height": 176.0,
    }
    assert manifest["placement_aspect_ratio"] == 276.0 / 176.0
    assert {
        "name": "ВАЖНЫЙ_КОНТЕНТ_КП",
        "left": 40.0,
        "top": 50.0,
        "width": 100.0,
        "height": 80.0,
    } in manifest["forbidden_zones"]


def test_fit_drawing_to_anchor_preserves_aspect_ratio(monkeypatch):
    anchor = DummyRange()
    anchor.left = 10
    anchor.top = 20
    anchor.width = 400
    anchor.height = 300
    monkeypatch.setattr(excel, "_drawing_image_size", lambda path: (1000, 500))

    placement = excel._fit_drawing_to_anchor("drawing.jpg", anchor, padding=20)

    assert placement == {
        "left": 30.0,
        "top": 80.0,
        "width": 360.0,
        "height": 180.0,
    }


def test_write_artifact_manifest_records_drawing_placement(tmp_path):
    pdf_path = tmp_path / "offer.pdf"
    excel._write_artifact_manifest(
        pdf_path,
        {"inserted": True, "placement": {"left": 1.0, "top": 2.0, "width": 3.0, "height": 4.0}},
    )

    manifest_path = excel._artifact_manifest_path(pdf_path)

    assert manifest_path.exists()
    assert '"drawing_excel_placement"' in manifest_path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_sync_calculator_uses_effective_product(monkeypatch):
    calculators_dir = Path("tests_artifacts/calculators-sync")
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, "CALCULATORS_DIR", str(calculators_dir))

    calls = []

    class FakeYougile:
        @staticmethod
        async def sync_calculator_file(local_path, product_type):
            calls.append((Path(local_path).name, product_type))
            return {"updated": False}

    monkeypatch.setitem(__import__("sys").modules, "bot.services.yougile", FakeYougile)
    monkeypatch.delitem(__import__("sys").modules, "bot.services", raising=False)

    await excel._sync_calculator(excel.PRODUCT_BALCONIES, {"длина": "4500"})

    assert calls == [
        (
            excel.CALCULATOR_FILES[excel.PRODUCT_SMOKE_PASSAGES],
            excel.PRODUCT_SMOKE_PASSAGES,
        )
    ]
