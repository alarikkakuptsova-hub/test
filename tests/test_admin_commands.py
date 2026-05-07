from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from bot import db
from bot.handlers import admin, reports


class FakeMessage:
    def __init__(self, user_id: int, text: str) -> None:
        self.from_user = SimpleNamespace(id=user_id)
        self.text = text
        self.answer = AsyncMock()


class FakeState:
    def __init__(self) -> None:
        self.current_state = None
        self.cleared = False

    async def set_state(self, state) -> None:
        self.current_state = state

    async def clear(self) -> None:
        self.cleared = True


class FakeCallback:
    def __init__(self, user_id: int, data: str) -> None:
        self.from_user = SimpleNamespace(id=user_id)
        self.data = data
        self.message = SimpleNamespace(answer=AsyncMock(), edit_text=AsyncMock())
        self.answer = AsyncMock()
        self.bot = SimpleNamespace(send_message=AsyncMock())


@pytest_asyncio.fixture(autouse=True)
async def initialized_db():
    await db.init_memory()
    yield
    await db.close()


@pytest.mark.asyncio
async def test_approve_callback_adds_user_remove_callback_removes_user() -> None:
    admin._pending[777] = "Тест"

    approve_cb = FakeCallback(123456789, "access:approve:777")
    approve_result = await admin.handle_access_callback(approve_cb)
    users_after_add = await db.get_all_users()

    remove_cb = FakeCallback(123456789, "remove:777")
    remove_result = await admin.handle_remove_callback(remove_cb)
    users_after_remove = await db.get_all_users()

    assert approve_result["status"] == "approved"
    assert len(users_after_add) == 1
    assert users_after_add[0]["telegram_id"] == 777
    assert remove_result["status"] == "removed"
    assert users_after_remove == []


@pytest.mark.asyncio
async def test_recover_notifies_users() -> None:
    request_id = await db.create_request(user_id=111, status="error", error_type="excel")
    failure_id = await db.log_failure(user_id=111, request_id=request_id, error_type="excel")

    message = FakeMessage(123456789, "/recover")
    bot = SimpleNamespace(send_message=AsyncMock())

    result = await admin.handle_recover(message, bot)
    failures = await db.get_unrecovered_failures(datetime.now())

    assert result["status"] == "recovered"
    assert result["count"] == 1
    assert failures == []
    bot.send_message.assert_awaited_once_with(111, admin.RECOVERED_TEXT)
    message.answer.assert_awaited_once_with("Уведомлено: 1 пользователей")
    assert failure_id == 1


@pytest.mark.asyncio
async def test_adduser_adds_user_manually() -> None:
    message = FakeMessage(123456789, "/adduser 777 Иван Петров")

    result = await admin.handle_adduser(message)
    users = await db.get_all_users()

    assert result == {"status": "added", "telegram_id": 777, "name": "Иван Петров"}
    assert len(users) == 1
    assert users[0]["telegram_id"] == 777
    assert users[0]["name"] == "Иван Петров"
    assert users[0]["added_at"]
    message.answer.assert_awaited_once_with("Пользователь Иван Петров (777) добавлен в whitelist.")


@pytest.mark.asyncio
async def test_adduser_validates_format() -> None:
    message = FakeMessage(123456789, "/adduser 777")

    result = await admin.handle_adduser(message)

    assert result == {"status": "invalid_format"}
    message.answer.assert_awaited_once_with("Формат: /adduser <telegram_id> <name>")


@pytest.mark.asyncio
async def test_removeuser_accepts_direct_id() -> None:
    await db.add_user(777, "Иван Петров")
    message = FakeMessage(123456789, "/removeuser 777")

    result = await admin.handle_removeuser(message)

    assert result == {"status": "removed", "telegram_id": 777}
    assert await db.get_all_users() == []
    message.answer.assert_awaited_once_with("Пользователь 777 удалён из whitelist.")


@pytest.mark.asyncio
async def test_errors_command_groups_categories() -> None:
    await db.log_failure(user_id=111, request_id=None, error_type="excel_com_unavailable")
    await db.log_failure(user_id=112, request_id=None, error_type="excel")
    await db.log_failure(user_id=113, request_id=None, error_type="yougile")
    message = FakeMessage(123456789, "/errors")

    result = await admin.handle_errors(message)

    assert result["status"] == "listed"
    assert result["count"] == 3
    assert result["categories"] == {"Excel": 2, "YouGile": 1}
    text = message.answer.await_args.args[0]
    assert "- Excel: 2" in text
    assert "- YouGile: 1" in text


@pytest.mark.asyncio
async def test_stats_command_sends_business_summary() -> None:
    await db.create_request(user_id=111, product_type="Р РµРµС‡РЅС‹Рµ С„Р°СЃР°РґС‹", status="completed")
    await db.create_request(user_id=111, product_type="Р РµРµС‡РЅС‹Рµ С„Р°СЃР°РґС‹", status="completed")
    await db.create_request(user_id=112, product_type="РљРѕСЂРѕР±Р° РєРѕРЅРґРёС†РёРѕРЅРµСЂРѕРІ", status="error", error_type="excel")
    message = FakeMessage(123456789, "/stats 14")

    result = await admin.handle_stats(message)

    assert result == {"status": "sent", "days": 14}
    text = message.answer.await_args.args[0]
    assert "Заявок всего: 3" in text
    assert "КП создано: 2" in text
    assert "- Р РµРµС‡РЅС‹Рµ С„Р°СЃР°РґС‹: 2" in text
    assert "- 111: 2" in text


@pytest.mark.asyncio
async def test_non_admin_is_denied() -> None:
    bot = SimpleNamespace(send_message=AsyncMock())
    messages = [
        FakeMessage(999, "/adduser 100 Test"),
        FakeMessage(999, "/removeuser 100"),
        FakeMessage(999, "/listusers"),
        FakeMessage(999, "/recover"),
        FakeMessage(999, "/report"),
        FakeMessage(999, "/stats"),
    ]

    results = [
        await admin.handle_adduser(messages[0]),
        await admin.handle_removeuser(messages[1]),
        await admin.handle_listusers(messages[2]),
        await admin.handle_recover(messages[3], bot),
        await reports.handle_report(messages[4]),
        await admin.handle_stats(messages[5]),
    ]

    assert [item["status"] for item in results] == ["denied"] * len(results)
    for message in messages:
        message.answer.assert_awaited_once_with(admin.ACCESS_DENIED_TEXT)
    assert await db.get_all_users() == []
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_listusers_formats_all_users() -> None:
    await db.add_user(200, "Иванова А.")
    await db.add_user(100, "Петров С.")
    message = FakeMessage(123456789, "/listusers")

    result = await admin.handle_listusers(message)

    assert result["status"] == "listed"
    text = message.answer.await_args.args[0]
    assert text.startswith("👥 Пользователи бота (2):")
    assert "Петров С. (ID: 100)" in text
    assert "Иванова А. (ID: 200)" in text


@pytest.mark.asyncio
async def test_report_shows_period_keyboard() -> None:
    message = FakeMessage(123456789, "/report")

    result = await reports.handle_report(message)

    assert result["status"] == "keyboard_shown"
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "Выберите период:"


@pytest.mark.asyncio
async def test_report_callback_today_sends_report(monkeypatch: pytest.MonkeyPatch) -> None:
    callback = FakeCallback(123456789, "report:today")
    state = FakeState()
    generate_report = AsyncMock(return_value="report body")
    monkeypatch.setattr(reports.reporting, "generate_report", generate_report)

    result = await reports.handle_report_callback(callback, state)

    assert result["status"] == "sent"
    assert result["period"] == "today"
    generate_report.assert_awaited_once()
    callback.message.answer.assert_awaited_once_with("report body")
    callback.answer.assert_awaited_once()


@pytest.mark.asyncio
async def test_report_callback_custom_enters_fsm() -> None:
    callback = FakeCallback(123456789, "report:custom")
    state = FakeState()

    result = await reports.handle_report_callback(callback, state)

    assert result["status"] == "waiting_custom"
    assert state.current_state is not None
    callback.message.answer.assert_awaited_once_with(reports.CUSTOM_PERIOD_PROMPT)


@pytest.mark.asyncio
async def test_report_custom_invalid_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    message = FakeMessage(123456789, "bad-date 30.04.2026")
    state = FakeState()
    generate_report = AsyncMock()
    monkeypatch.setattr(reports.reporting, "generate_report", generate_report)

    result = await reports.handle_report_custom_dates(message, state)

    assert result["status"] == "invalid_dates"
    message.answer.assert_awaited_once_with(reports.CUSTOM_PERIOD_ERROR)
    generate_report.assert_not_awaited()


@pytest.mark.asyncio
async def test_report_custom_valid_dates_sends_report(monkeypatch: pytest.MonkeyPatch) -> None:
    message = FakeMessage(123456789, "01.04.2026 30.04.2026")
    state = FakeState()
    generate_report = AsyncMock(return_value="report body")
    monkeypatch.setattr(reports.reporting, "generate_report", generate_report)

    result = await reports.handle_report_custom_dates(message, state)

    assert result["status"] == "sent"
    generate_report.assert_awaited_once()
    message.answer.assert_awaited_once_with("report body")
    assert state.cleared
