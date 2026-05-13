import importlib

import asyncio
import pytest

from bot import locks
from bot.states import DigestCallback, IntakeForm


def test_locks_are_singletons():
    reloaded = importlib.import_module("bot.locks")

    assert reloaded.stt_llm_lock is locks.stt_llm_lock
    assert reloaded.excel_lock is locks.excel_lock
    assert isinstance(locks.stt_llm_lock, asyncio.Lock)
    assert isinstance(locks.excel_lock, asyncio.Lock)
    assert reloaded.stt_llm_queue is locks.stt_llm_queue
    assert locks.stt_llm_queue.lock is locks.stt_llm_lock


@pytest.mark.asyncio
async def test_job_queue_reports_queued_state_while_processing():
    queue = locks.JobQueue(estimate_minutes_per_job=3)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def worker():
        async with queue.job():
            entered.set()
            await release.wait()

    task = asyncio.create_task(worker())
    await entered.wait()

    status = queue.status_for_next_job()

    release.set()
    await task

    assert status.state == "queued"
    assert status.processing is True
    assert status.estimate_minutes == 3
    assert queue.status_for_next_job().state == "processing"


def test_intake_form_states_declared():
    states = {
        IntakeForm.waiting_intake_collect.state,
        IntakeForm.waiting_product_type.state,
        IntakeForm.waiting_params.state,
        IntakeForm.waiting_resume_confirm.state,
        IntakeForm.waiting_confirm.state,
        IntakeForm.waiting_client_name.state,
        IntakeForm.waiting_client_confirm.state,
        IntakeForm.waiting_edit_value.state,
        IntakeForm.waiting_cancel_confirm.state,
        IntakeForm.waiting_drawing.state,
        IntakeForm.waiting_drawing_decision.state,
        IntakeForm.waiting_drawing_upload.state,
        IntakeForm.waiting_drawing_page.state,
        IntakeForm.waiting_next_date.state,
    }

    assert states == {
        "IntakeForm:waiting_intake_collect",
        "IntakeForm:waiting_product_type",
        "IntakeForm:waiting_params",
        "IntakeForm:waiting_resume_confirm",
        "IntakeForm:waiting_confirm",
        "IntakeForm:waiting_client_name",
        "IntakeForm:waiting_client_confirm",
        "IntakeForm:waiting_edit_value",
        "IntakeForm:waiting_cancel_confirm",
        "IntakeForm:waiting_drawing",
        "IntakeForm:waiting_drawing_decision",
        "IntakeForm:waiting_drawing_upload",
        "IntakeForm:waiting_drawing_page",
        "IntakeForm:waiting_next_date",
    }


def test_digest_callback_states_declared():
    states = {
        DigestCallback.waiting_reschedule_date.state,
    }

    assert states == {
        "DigestCallback:waiting_reschedule_date",
    }
