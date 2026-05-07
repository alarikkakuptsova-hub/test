import asyncio
from pathlib import Path

import pytest
import subprocess

from bot.services import excel


class DummyRange:
    def __init__(self):
        self.value = None


class DummySheet:
    def __init__(self):
        self.cells = {}

    def range(self, cell_name):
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
    monkeypatch.setattr(excel, "fitz", type("FakeFitz", (), {"open": lambda path: DummyDoc(), "Matrix": lambda x, y: (x, y)}))
    pdf_path = Path("tests_artifacts") / "drawing.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.write_bytes(b"%PDF-1.4 test")

    prepared, temp_asset = excel._prepare_drawing_asset(str(pdf_path))

    assert prepared.endswith(".png")
    assert temp_asset is not None and temp_asset.exists()
    temp_asset.unlink()
    pdf_path.unlink()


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
