from __future__ import annotations

from datetime import date, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from bot.config import config
from bot.handlers import digest
from bot.services import reporting


def create_scheduler(bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="Asia/Vladivostok")
    scheduler.add_job(
        digest.send_morning_digest,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=0, timezone="Asia/Vladivostok"),
        args=[bot],
        id="morning_digest",
    )
    scheduler.add_job(
        digest.send_evening_digest,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=0, timezone="Asia/Vladivostok"),
        args=[bot],
        id="evening_digest",
    )
    scheduler.add_job(
        send_daily_report,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=0, timezone="Asia/Vladivostok"),
        args=[bot],
        id="daily_report",
    )
    scheduler.add_job(
        send_weekly_report,
        CronTrigger(day_of_week="fri", hour=18, minute=0, timezone="Asia/Vladivostok"),
        args=[bot],
        id="weekly_report",
    )
    scheduler.add_job(
        send_monthly_report,
        CronTrigger(day="last", hour=18, minute=0, timezone="Asia/Vladivostok"),
        args=[bot],
        id="monthly_report",
    )
    return scheduler


async def send_daily_report(bot) -> str:
    today = _today()
    return await _send_report(bot, today, today)


async def send_weekly_report(bot) -> str:
    today = _today()
    start = today - timedelta(days=today.weekday())
    return await _send_report(bot, start, today)


async def send_monthly_report(bot) -> str:
    today = _today()
    start = today.replace(day=1)
    return await _send_report(bot, start, today)


async def _send_report(bot, date_from: date, date_to: date) -> str:
    text = await reporting.generate_report(date_from, date_to)
    await bot.send_message(config.ADMIN_TELEGRAM_ID, text)
    return text


def _today() -> date:
    return date.today()
