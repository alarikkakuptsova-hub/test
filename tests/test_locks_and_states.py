import importlib

import asyncio

from bot import locks
from bot.states import DigestCallback, IntakeForm


def test_locks_are_singletons():
    reloaded = importlib.import_module("bot.locks")

    assert reloaded.stt_llm_lock is locks.stt_llm_lock
    assert reloaded.excel_lock is locks.excel_lock
    assert isinstance(locks.stt_llm_lock, asyncio.Lock)
    assert isinstance(locks.excel_lock, asyncio.Lock)


def test_intake_form_states_declared():
    states = {
        IntakeForm.waiting_product_type.state,
        IntakeForm.waiting_params.state,
        IntakeForm.waiting_confirm.state,
        IntakeForm.waiting_client_name.state,
        IntakeForm.waiting_client_confirm.state,
        IntakeForm.waiting_cancel_confirm.state,
        IntakeForm.waiting_drawing.state,
        IntakeForm.waiting_next_date.state,
    }

    assert states == {
        "IntakeForm:waiting_product_type",
        "IntakeForm:waiting_params",
        "IntakeForm:waiting_confirm",
        "IntakeForm:waiting_client_name",
        "IntakeForm:waiting_client_confirm",
        "IntakeForm:waiting_cancel_confirm",
        "IntakeForm:waiting_drawing",
        "IntakeForm:waiting_next_date",
    }


def test_digest_callback_states_declared():
    states = {
        DigestCallback.waiting_reschedule_date.state,
        DigestCallback.waiting_assign_step.state,
        DigestCallback.waiting_assign_date.state,
    }

    assert states == {
        "DigestCallback:waiting_reschedule_date",
        "DigestCallback:waiting_assign_step",
        "DigestCallback:waiting_assign_date",
    }
