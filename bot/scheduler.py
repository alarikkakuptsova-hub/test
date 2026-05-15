from __future__ import annotations

import os
from datetime import date, timedelta

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from bot.config import config
from bot.handlers import digest
from bot.services import reporting

_SCHEDULER_DB_PATH = os.path.join(config.DATA_DIR, "scheduler.db")
_JOB_DEFAULTS = {"misfire_grace_time": 3600, "coalesce": True}

_bot = None


def create_scheduler(bot) -> AsyncIOScheduler:
    global _bot
    _bot = bot

    jobstores = {"default": SQLAlchemyJobStore(url=f"sqlite:///{_SCHEDULER_DB_PATH}")}
    scheduler = AsyncIOScheduler(
        jobstores=jobstores,
        job_defaults=_JOB_DEFAULTS,
        timezone="Asia/Vladivostok",
    )
    scheduler.add_job(
        _morning_digest,
        CronTrigger(day_of_week="mon-fri", hour=9, minute=0, timezone="Asia/Vladivostok"),
        id="morning_digest",
        replace_existing=True,
    )
    scheduler.add_job(
        _evening_digest,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=0, timezone="Asia/Vladivostok"),
        id="evening_digest",
        replace_existing=True,
    )
    scheduler.add_job(
        _daily_report,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=0, timezone="Asia/Vladivostok"),
        id="daily_report",
        replace_existing=True,
    )
    scheduler.add_job(
        _weekly_report,
        CronTrigger(day_of_week="fri", hour=18, minute=0, timezone="Asia/Vladivostok"),
        id="weekly_report",
        replace_existing=True,
    )
    scheduler.add_job(
        _monthly_report,
        CronTrigger(day="last", hour=18, minute=0, timezone="Asia/Vladivostok"),
        id="monthly_report",
        replace_existing=True,
    )
    return scheduler


async def _morning_digest() -> None:
    await digest.send_morning_digest(_bot)


async def _evening_digest() -> None:
    await digest.send_evening_digest(_bot)


async def _daily_report() -> None:
    await send_daily_report(_bot)


async def _weekly_report() -> None:
    await send_weekly_report(_bot)


async def _monthly_report() -> None:
    await send_monthly_report(_bot)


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
