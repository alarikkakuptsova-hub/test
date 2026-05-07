from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.exceptions import TelegramNetworkError

from bot import db
from bot import main as main_module
from bot import scheduler as scheduler_module
from bot.config import Settings, config


class FakeScheduler:
    def __init__(self) -> None:
        self.started = False
        self.running = False

    def start(self) -> None:
        self.started = True
        self.running = True

    def shutdown(self, wait: bool = False) -> None:
        self.running = False


class FakeDispatcher:
    def __init__(self) -> None:
        self.started = False
        self.bot = None

    async def start_polling(self, bot) -> None:
        self.started = True
        self.bot = bot


class FakeBot:
    def __init__(self) -> None:
        self.send_message = AsyncMock()
        self.set_my_commands = AsyncMock()
        self.session = SimpleNamespace(close=AsyncMock())


class FakeMessage:
    def __init__(self, user_id: int = 1) -> None:
        self.answer = AsyncMock()
        self.from_user = SimpleNamespace(id=user_id)


def test_create_scheduler_registers_five_jobs() -> None:
    scheduler = scheduler_module.create_scheduler(FakeBot())
    jobs = scheduler.get_jobs()

    assert len(jobs) == 5
    assert [job.id for job in jobs] == [
        "morning_digest",
        "evening_digest",
        "daily_report",
        "weekly_report",
        "monthly_report",
    ]


@pytest.mark.asyncio
async def test_report_jobs_target_admin_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    bot = FakeBot()
    generate_report = AsyncMock(return_value="report body")
    monkeypatch.setattr(scheduler_module.reporting, "generate_report", generate_report)

    text = await scheduler_module.send_daily_report(bot)

    assert text == "report body"
    bot.send_message.assert_awaited_once()
    args = bot.send_message.await_args.args
    assert args[0] == config.ADMIN_TELEGRAM_ID
    assert args[1] == "report body"


def test_env_example_lists_required_settings() -> None:
    env_text = open(".env.example", encoding="utf-8").read()

    for field_name in Settings.model_fields:
        assert f"{field_name}=" in env_text


@pytest.mark.asyncio
async def test_start_handler_replies() -> None:
    message = FakeMessage()

    result = await main_module.handle_start(message)

    assert result["status"] == "ok"
    text = message.answer.await_args.args[0]
    assert "Бот запущен. Можно отправлять заявку." in text
    assert "Ограждения для застеклённых лоджий" in text
    assert "Ограждения для незадымляемых переходов" in text
    assert "Короба кондиционеров" in text
    assert "/getaccess — запросить доступ" in text


@pytest.mark.asyncio
async def test_start_handler_lists_admin_commands() -> None:
    message = FakeMessage(config.ADMIN_TELEGRAM_ID)

    result = await main_module.handle_start(message)

    assert result["status"] == "ok"
    text = message.answer.await_args.args[0]
    assert "/dryrun — проверить заявку без Excel, Sheets и YouGile" in text
    assert "/errors — ошибки за последние 24 часа по категориям" in text
    assert "/resume — продолжить незавершённую заявку" in text
    assert "/adduser — добавить пользователя вручную" in text


@pytest.mark.asyncio
async def test_set_commands_lists_available_user_and_admin_commands() -> None:
    bot = FakeBot()

    await main_module._set_commands(bot)

    assert bot.set_my_commands.await_count == 2
    user_commands = bot.set_my_commands.await_args_list[0].args[0]
    admin_commands = bot.set_my_commands.await_args_list[1].args[0]

    assert [command.command for command in user_commands] == [
        "start",
        "getaccess",
        "cancel",
    ]
    assert {command.command for command in admin_commands} == {
        "start",
        "getaccess",
        "cancel",
        "adduser",
        "removeuser",
        "listusers",
        "recover",
        "resume",
        "errors",
        "stats",
        "dryrun",
        "digest",
        "report",
    }
    dryrun = next(command for command in admin_commands if command.command == "dryrun")
    assert dryrun.description == "Тест заявки без Excel, Sheets и YouGile"


@pytest.mark.asyncio
async def test_run_bot_initializes_db_and_starts_scheduler_before_polling(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bot = FakeBot()
    fake_dp = FakeDispatcher()
    fake_scheduler = FakeScheduler()
    call_order: list[str] = []

    async def fake_create_runtime():
        return fake_bot, fake_dp, fake_scheduler

    async def fake_close() -> None:
        call_order.append("db.close")

    async def fake_polling(bot) -> None:
        call_order.append("polling")
        fake_dp.bot = bot

    def fake_start() -> None:
        call_order.append("scheduler.start")
        fake_scheduler.started = True
        fake_scheduler.running = True

    def fake_shutdown(wait: bool = False) -> None:
        call_order.append("scheduler.shutdown")
        fake_scheduler.running = False

    monkeypatch.setattr(main_module, "create_runtime", fake_create_runtime)
    monkeypatch.setattr(fake_dp, "start_polling", fake_polling)
    monkeypatch.setattr(fake_scheduler, "start", fake_start)
    monkeypatch.setattr(fake_scheduler, "shutdown", fake_shutdown)
    monkeypatch.setattr(main_module.db, "close", fake_close)
    monkeypatch.setattr(main_module.yougile, "close_session", AsyncMock())

    await main_module.run_bot()

    assert call_order[0] == "scheduler.start"
    assert "polling" in call_order
    assert call_order.index("scheduler.start") < call_order.index("polling")
    fake_bot.session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_run_bot_continues_to_polling_when_set_commands_hits_network_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_bot = FakeBot()
    fake_dp = FakeDispatcher()
    fake_scheduler = FakeScheduler()
    call_order: list[str] = []

    async def fake_create_runtime():
        return fake_bot, fake_dp, fake_scheduler

    async def fake_close() -> None:
        call_order.append("db.close")

    async def fake_polling(bot) -> None:
        call_order.append("polling")
        fake_dp.bot = bot

    async def fake_set_commands(bot) -> None:
        raise TelegramNetworkError(method="setMyCommands", message="network down")

    def fake_start() -> None:
        call_order.append("scheduler.start")
        fake_scheduler.started = True
        fake_scheduler.running = True

    def fake_shutdown(wait: bool = False) -> None:
        call_order.append("scheduler.shutdown")
        fake_scheduler.running = False

    monkeypatch.setattr(main_module, "create_runtime", fake_create_runtime)
    monkeypatch.setattr(fake_dp, "start_polling", fake_polling)
    monkeypatch.setattr(fake_scheduler, "start", fake_start)
    monkeypatch.setattr(fake_scheduler, "shutdown", fake_shutdown)
    monkeypatch.setattr(main_module, "_set_commands", fake_set_commands)
    monkeypatch.setattr(main_module.db, "close", fake_close)
    monkeypatch.setattr(main_module.yougile, "close_session", AsyncMock())

    await main_module.run_bot()

    assert "polling" in call_order
    assert call_order.index("scheduler.start") < call_order.index("polling")
    fake_bot.session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_run_bot_retries_polling_after_telegram_network_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_bot = FakeBot()
    fake_dp = FakeDispatcher()
    fake_scheduler = FakeScheduler()
    attempts = {"count": 0}
    call_order: list[str] = []

    async def fake_create_runtime():
        return fake_bot, fake_dp, fake_scheduler

    async def fake_close() -> None:
        call_order.append("db.close")

    async def fake_polling(bot) -> None:
        attempts["count"] += 1
        call_order.append(f"polling-{attempts['count']}")
        if attempts["count"] == 1:
            raise TelegramNetworkError(method="getMe", message="network down")

    async def fake_sleep(seconds: int) -> None:
        call_order.append(f"sleep-{seconds}")

    def fake_start() -> None:
        call_order.append("scheduler.start")
        fake_scheduler.started = True
        fake_scheduler.running = True

    def fake_shutdown(wait: bool = False) -> None:
        call_order.append("scheduler.shutdown")
        fake_scheduler.running = False

    monkeypatch.setattr(main_module, "create_runtime", fake_create_runtime)
    monkeypatch.setattr(fake_dp, "start_polling", fake_polling)
    monkeypatch.setattr(fake_scheduler, "start", fake_start)
    monkeypatch.setattr(fake_scheduler, "shutdown", fake_shutdown)
    monkeypatch.setattr(main_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(main_module.db, "close", fake_close)
    monkeypatch.setattr(main_module.yougile, "close_session", AsyncMock())

    await main_module.run_bot()

    assert attempts["count"] == 2
    assert "sleep-3" in call_order
    fake_bot.session.close.assert_awaited_once()
