import asyncio
from pathlib import Path

import pytest

from bot.services import excel


def test_fill_and_export_uses_known_calculator_file(monkeypatch):
    calculators_dir = Path("tests_artifacts/calculators")
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, "CALCULATORS_DIR", str(calculators_dir))
    filename = excel.CALCULATOR_FILES[excel.PRODUCT_BALCONIES]
    calculator = calculators_dir / filename
    calculator.write_text("stub", encoding="utf-8")

    resolved = excel._resolve_calculator_path(excel.PRODUCT_BALCONIES)

    assert resolved == calculator.resolve()


def test_fill_and_export_raises_for_unknown_product(monkeypatch):
    calculators_dir = Path("tests_artifacts/calculators")
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, "CALCULATORS_DIR", str(calculators_dir))

    with pytest.raises(ValueError, match="Unknown product"):
        excel._resolve_calculator_path("unknown-product")


@pytest.mark.asyncio
async def test_fill_and_export_kills_excel_on_timeout(monkeypatch):
    calculators_dir = Path("tests_artifacts/calculators")
    calculators_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(excel.config, "CALCULATORS_DIR", str(calculators_dir))
    filename = excel.CALCULATOR_FILES[excel.PRODUCT_BALCONIES]
    (calculators_dir / filename).write_text("stub", encoding="utf-8")

    async def fake_wait_for(awaitable, timeout):
        await awaitable
        raise asyncio.TimeoutError

    class DummyLoop:
        def run_in_executor(self, executor, func):
            async def _runner():
                return None

            return _runner()

    killed = []

    monkeypatch.setattr(excel.asyncio, "get_running_loop", lambda: DummyLoop())
    monkeypatch.setattr(excel.asyncio, "wait_for", fake_wait_for)
    monkeypatch.setattr(excel, "_kill_excel", lambda: killed.append(True))

    with pytest.raises(asyncio.TimeoutError):
        await excel.fill_and_export(
            excel.PRODUCT_BALCONIES,
            {},
            None,
            str(Path("tests_artifacts/output.pdf")),
        )

    assert killed == [True]
