from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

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
        self.message = SimpleNamespace(answer=AsyncMock())
        self.answer = AsyncMock()


@pytest.mark.asyncio
async def test_adduser_removes_on_removeuser() -> None:
    await db.init_memory()
    message = FakeMessage(123456789, "/adduser 777 Тест")

    add_result = await admin.handle_adduser(message)
    users_after_add = await db.get_all_users()

    remove_message = FakeMessage(123456789, "/removeuser 777")
    remove_result = await admin.handle_removeuser(remove_message)
    users_after_remove = await db.get_all_users()

    assert add_result["status"] == "added"
    assert len(users_after_add) == 1
    assert users_after_add[0]["telegram_id"] == 777
    assert remove_result["status"] == "removed"
    assert users_after_remove == []
    message.answer.assert_awaited_once_with("✅ Пользователь добавлен: Тест")
    remove_message.answer.assert_awaited_once_with("✅ Пользователь удалён")


@pytest.mark.asyncio
async def test_recover_notifies_users() -> None:
    await db.init_memory()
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
async def test_non_admin_is_denied() -> None:
    await db.init_memory()
    bot = SimpleNamespace(send_message=AsyncMock())
    messages = [
        FakeMessage(999, "/adduser 100 Тест"),
        FakeMessage(999, "/removeuser 100"),
        FakeMessage(999, "/listusers"),
        FakeMessage(999, "/recover"),
        FakeMessage(999, "/report"),
    ]

    results = [
        await admin.handle_adduser(messages[0]),
        await admin.handle_removeuser(messages[1]),
        await admin.handle_listusers(messages[2]),
        await admin.handle_recover(messages[3], bot),
        await reports.handle_report(messages[4]),
    ]

    assert [item["status"] for item in results] == ["denied"] * 5
    for message in messages:
        message.answer.assert_awaited_once_with(admin.ACCESS_DENIED_TEXT)
    assert await db.get_all_users() == []
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_listusers_formats_all_users() -> None:
    await db.init_memory()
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
    await db.init_memory()
    message = FakeMessage(123456789, "01.04.2026 30.04.2026")
    state = FakeState()
    generate_report = AsyncMock(return_value="report body")
    monkeypatch.setattr(reports.reporting, "generate_report", generate_report)

    result = await reports.handle_report_custom_dates(message, state)

    assert result["status"] == "sent"
    generate_report.assert_awaited_once()
    message.answer.assert_awaited_once_with("report body")
    assert state.cleared
