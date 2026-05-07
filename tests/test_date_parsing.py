from datetime import date, datetime

import pytest
import pytest_asyncio

from bot import db
from bot.services import contacts, reporting


@pytest_asyncio.fixture(autouse=True)
async def initialized_db():
    await db.init_memory()
    yield
    await db.close()


def test_relative_plus3():
    assert reporting.parse_relative_date("+3", date(2026, 4, 27)) == date(2026, 4, 30)


def test_relative_plus7():
    assert reporting.parse_relative_date("+7", date(2026, 4, 27)) == date(2026, 5, 4)


def test_relative_plus14():
    assert reporting.parse_relative_date("+14", date(2026, 4, 27)) == date(2026, 5, 11)


def test_custom_date_valid():
    assert reporting.parse_date_str("30.04.2026") == date(2026, 4, 30)


def test_custom_date_invalid():
    assert reporting.parse_date_str("invalid") is None


def test_custom_date_wrong_format():
    assert reporting.parse_date_str("2026-04-30") is None


@pytest.mark.asyncio
async def test_search_contact_returns_first_match():
    await db.create_contact("ООО Ромашка", "+79990000001")
    await db.create_contact("ООО Ромашка Север", "+79990000002")

    result = await contacts.search_contact("Ромашка")

    assert result is not None
    assert result["name"] == "ООО Ромашка"


@pytest.mark.asyncio
async def test_generate_report_formats_sections():
    await db.create_request(user_id=101, product_type="Балконы / ограждения", status="completed")
    request_id = await db.create_request(user_id=102, product_type="Реечные фасады", status="error", error_type="excel")
    await db.log_failure(user_id=102, request_id=request_id, error_type="excel")

    result = await reporting.generate_report(date.today(), date.today())

    assert "📋 Отчёт" in result
    assert "👥 Всего заявок: 2" in result
    assert "✅ Выполнено: 1" in result
    assert "⚠️ Ошибки: 1" in result
    assert "→ Ограждения для застеклённых лоджий: 1" in result
    assert "→ Реечные фасады: 1" in result
    assert "⚠️ Сбои Excel: 1" in result


@pytest.mark.asyncio
async def test_generate_stats_empty_sections_are_readable():
    result = await reporting.generate_stats(7)

    assert "- нет данных" in result
    assert "РЅРµС‚" not in result
