import asyncio
from pathlib import Path

import pytest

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
            'КП': DummySheet(),
        }


def test_fill_and_export_uses_known_calculator_file(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))
    filename = excel.CALCULATOR_FILES[excel.PRODUCT_BALCONIES]
    calculator = calculators_dir / filename
    calculator.write_text('stub', encoding='utf-8')

    resolved = excel._resolve_calculator_path(excel.PRODUCT_BALCONIES)

    assert resolved == calculator.resolve()


def test_fill_and_export_raises_for_unknown_product(monkeypatch):
    calculators_dir = Path('tests_artifacts/calculators')
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, 'CALCULATORS_DIR', str(calculators_dir))

    with pytest.raises(ValueError, match='Unknown product'):
        excel._resolve_calculator_path('unknown-product')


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


def test_write_order_meta_populates_kp_sheet():
    workbook = DummyWorkbook()

    excel._write_order_meta(
        workbook,
        {
            'object_name': 'ЖК Тест',
            'client_name': 'ООО Ромашка',
            'client_phone': '+79990000000',
            'delivery_date': '20.05.2026',
        },
    )

    kp = workbook.sheets['КП'].cells
    assert kp['A6'].value == 'Коммерческое предложение. Объект "ЖК Тест"'
    assert kp['B9'].value == 'Клиент:'
    assert kp['C9'].value == 'ООО Ромашка'
    assert kp['A70'].value == 11
    assert kp['B70'].value == 'Желаемая дата поставки на объект: 20.05.2026'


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

    with pytest.raises(asyncio.TimeoutError):
        await excel.fill_and_export(
            excel.PRODUCT_BALCONIES,
            {},
            None,
            str(Path('tests_artifacts/output.pdf')),
        )

    assert killed == [True]
