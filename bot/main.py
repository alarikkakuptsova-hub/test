from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher, Router
from aiogram.exceptions import TelegramNetworkError
from aiogram.filters import Command
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

from bot import db
from bot.config import config
from bot.handlers import admin, digest, intake, reports
from bot.middleware import FSMTTLMiddleware, WhitelistMiddleware
from bot.scheduler import create_scheduler
from bot.services import yougile

logger = logging.getLogger(__name__)


def create_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    dp.update.middleware.register(WhitelistMiddleware())
    dp.update.middleware.register(FSMTTLMiddleware())
    dp.include_router(_build_start_router())
    dp.include_router(intake.router)
    dp.include_router(digest.router)
    dp.include_router(admin.router)
    dp.include_router(reports.router)
    return dp


def _build_start_router() -> Router:
    router = Router()

    @router.message(Command("start"))
    async def start_handler(message) -> None:
        await handle_start(message)

    return router


async def handle_start(message) -> dict[str, str]:
    user = getattr(message, "from_user", None)
    is_admin = user is not None and int(user.id) == config.ADMIN_TELEGRAM_ID
    lines = [
        "Бот запущен. Можно отправлять заявку.",
        "",
        "Поддерживаемые продукты:",
        "• Ограждения для застеклённых лоджий",
        "• Ограждения для незадымляемых переходов",
        "• Реечные потолки",
        "• Реечные фасады",
        "• Короба кондиционеров",
        "",
        "Команды:",
        "/start — начать работу",
        "/cancel — отменить текущую заявку",
    ]
    if is_admin:
        lines.extend([
            "/dryrun — проверить заявку без Excel, Sheets и YouGile",
            "/resume — продолжить незавершённую заявку",
            "/errors — ошибки за последние 24 часа по категориям",
            "/stats — сводка КП за период",
            "/digest — показать дайджест задач",
            "/report — отчёт по задачам за период",
            "/listusers — список пользователей",
            "/adduser — добавить пользователя вручную",
            "/removeuser — удалить пользователя",
            "/recover — уведомить пользователей о восстановлении после сбоев",
        ])
    else:
        lines.append("/getaccess — запросить доступ")
    text = "\n".join(lines)
    await message.answer(text)
    return {"status": "ok", "text": text}


async def _set_commands(bot: Bot) -> None:
    user_commands = [
        BotCommand(command="start", description="Начать работу"),
        BotCommand(command="getaccess", description="Запросить доступ"),
        BotCommand(command="cancel", description="Отменить"),
    ]
    admin_commands = user_commands + [
        BotCommand(command="adduser", description="Добавить пользователя"),
        BotCommand(command="removeuser", description="Удалить пользователя"),
        BotCommand(command="listusers", description="Список пользователей"),
        BotCommand(command="recover", description="Восстановление после сбоев"),
        BotCommand(command="resume", description="Продолжить незавершённую заявку"),
        BotCommand(command="errors", description="Ошибки по категориям"),
        BotCommand(command="stats", description="Сводка КП за период"),
        BotCommand(command="dryrun", description="Тест заявки без Excel, Sheets и YouGile"),
        BotCommand(command="digest", description="Показать дайджест задач"),
        BotCommand(command="report", description="Статистика за период"),
    ]
    await bot.set_my_commands(user_commands, scope=BotCommandScopeDefault())
    await bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=config.ADMIN_TELEGRAM_ID))


async def create_runtime() -> tuple[Bot, Dispatcher, object]:
    await db.init(config.DATA_DIR)
    bot = Bot(token=config.BOT_TOKEN)
    dp = create_dispatcher()
    scheduler = create_scheduler(bot)
    return bot, dp, scheduler


async def run_bot() -> None:
    bot, dp, scheduler = await create_runtime()
    try:
        scheduler.start()
        try:
            await _set_commands(bot)
        except TelegramNetworkError:
            logger.warning("Failed to set bot commands due to Telegram network error; continuing to polling")
        while True:
            try:
                await dp.start_polling(bot)
                break
            except TelegramNetworkError:
                logger.warning("Telegram network error during polling startup; retrying in 3 seconds")
                await asyncio.sleep(3)
    finally:
        await shutdown_runtime(bot, scheduler)


async def shutdown_runtime(bot: Bot, scheduler) -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
    await yougile.close_session()
    await db.close()
    await bot.session.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
