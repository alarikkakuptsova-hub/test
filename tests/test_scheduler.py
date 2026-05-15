import pytest
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from bot import scheduler as scheduler_module

_EXPECTED_JOB_IDS = {
    "morning_digest",
    "evening_digest",
    "daily_report",
    "weekly_report",
    "monthly_report",
}


@pytest.mark.asyncio
async def test_scheduler_persists_jobs_across_restarts(tmp_path, monkeypatch):
    db_path = str(tmp_path / "scheduler.db")
    monkeypatch.setattr(scheduler_module, "_SCHEDULER_DB_PATH", db_path)

    # First run writes the cron jobs into the SQLAlchemy job store on start.
    first = scheduler_module.create_scheduler(bot=object())
    first.start(paused=True)
    assert {job.id for job in first.get_jobs()} == _EXPECTED_JOB_IDS
    first.shutdown(wait=False)

    # A scheduler that adds no jobs of its own must still see them: proof the
    # jobs survived on disk rather than only in the first scheduler's memory.
    probe = AsyncIOScheduler(
        jobstores={"default": SQLAlchemyJobStore(url=f"sqlite:///{db_path}")}
    )
    probe.start(paused=True)
    persisted = {job.id for job in probe.get_jobs()}
    probe.shutdown(wait=False)
    assert persisted == _EXPECTED_JOB_IDS

    # Second run on the same database reuses the stored jobs. replace_existing
    # must keep exactly one job per id instead of duplicating on every restart.
    second = scheduler_module.create_scheduler(bot=object())
    second.start(paused=True)
    restored = [job.id for job in second.get_jobs()]
    second.shutdown(wait=False)
    assert sorted(restored) == sorted(_EXPECTED_JOB_IDS)
    assert len(restored) == len(_EXPECTED_JOB_IDS)
