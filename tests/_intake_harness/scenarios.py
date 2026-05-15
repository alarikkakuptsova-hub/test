from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Awaitable, Callable
from unittest.mock import patch

from bot import db
from bot.handlers import intake

from tests._intake_harness.bot_session import DummyState
from tests._intake_harness.services import IntakeServicePatches, ServiceRecorder


USER_ID = 5


@dataclass
class ScenarioOutcome:
    name: str
    passed: bool
    elapsed: float
    errors: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None


def base_order_data(request_id: int, *, dry_run: bool = False, drawing_path: str | None = None) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "product_type": intake.llm.PRODUCT_BALCONIES,
        "params": {"длина": "2000"},
        "client_name": "ООО Ромашка",
        "client_phone": "+79990000000",
        "object_name": "ЖК Rehearsal",
        "quantity": 1,
        "delivery_date": "20.05.2026",
        "delivery_city": "Хабаровск",
        "defaults_confirmed": True,
        "drawing_path": drawing_path,
        "dry_run": dry_run,
        "state_updated_at": time.time(),
    }


async def run_scenario(
    name: str,
    func: Callable[[Path], Awaitable[tuple[dict[str, Any], list[str]]]],
) -> ScenarioOutcome:
    started = time.perf_counter()
    try:
        with TemporaryDirectory(prefix=f"{name}-") as temp_dir:
            temp_path = Path(temp_dir)
            with patch.object(intake.config, "DATA_DIR", str(temp_path / "data")):
                await db.init_memory()
                try:
                    result, errors = await func(temp_path)
                finally:
                    await db.close()
        return ScenarioOutcome(
            name=name,
            passed=not errors,
            elapsed=time.perf_counter() - started,
            errors=errors,
            result=result,
        )
    except Exception as exc:
        return ScenarioOutcome(
            name=name,
            passed=False,
            elapsed=time.perf_counter() - started,
            errors=[f"unexpected_exception:{type(exc).__name__}:{exc}"],
        )


async def dry_run_no_drawing(temp_path: Path) -> tuple[dict[str, Any], list[str]]:
    request_id = await db.create_request(user_id=USER_ID)
    state = DummyState()
    await state.update_data(**base_order_data(request_id, dry_run=True))

    result = await intake.continue_after_params(USER_ID, state)
    request = await db.get_request(request_id)
    operations = await db.get_operation_log(request_id)

    errors: list[str] = []
    _expect(result.get("status") == "dry_run_completed", errors, "expected dry_run_completed")
    _expect(request is not None and request.get("status") == "completed", errors, "expected completed dry-run request")
    _expect(operations == [], errors, f"expected no external operations, got {operations!r}")
    return result, errors


async def flow_no_drawing(temp_path: Path) -> tuple[dict[str, Any], list[str]]:
    from tests._intake_harness.excel import fake_excel_export

    request_id = await db.create_request(user_id=USER_ID)
    state = DummyState()
    await state.update_data(**base_order_data(request_id))
    recorder = ServiceRecorder()

    with IntakeServicePatches(recorder, excel_exporter=fake_excel_export):
        result = await intake.continue_after_params(USER_ID, state)

    request = await db.get_request(request_id)
    operations = await db.get_operation_log(request_id)
    errors = _assert_completed_acceptance(result, request)
    _expect(Path(result.get("pdf_path", "")).exists(), errors, "expected PDF to exist")
    _expect(recorder.count_committed("excel") == 1, errors, "expected one excel export")
    _expect(recorder.count_committed("sheets") == 1, errors, "expected one sheets write")
    _expect(recorder.count_committed("yougile_card") == 1, errors, "expected one YouGile card")
    _expect(recorder.count_committed("yougile_pdf") == 1, errors, "expected one YouGile PDF upload")
    _expect(_completed_stages(operations) == ["contact", "excel", "sheets", "yougile_card", "yougile_pdf"], errors, "unexpected operation stages")
    return result, errors


async def flow_with_drawing(temp_path: Path) -> tuple[dict[str, Any], list[str]]:
    from tests._intake_harness.excel import fake_excel_export
    from tests._intake_harness.pdf import write_drawing_png

    drawing_path = write_drawing_png(temp_path / "drawing.png")
    request_id = await db.create_request(user_id=USER_ID)
    state = DummyState()
    await state.update_data(
        **base_order_data(request_id, drawing_path=str(drawing_path)),
        drawing_selection={"selected_image_path": str(drawing_path), "source_path": str(drawing_path)},
    )
    recorder = ServiceRecorder()

    with IntakeServicePatches(recorder, excel_exporter=fake_excel_export):
        result = await intake.continue_after_params(USER_ID, state)

    request = await db.get_request(request_id)
    errors = _assert_completed_acceptance(result, request)
    manifest = result.get("artifact_manifest") or {}
    drawing_visual = manifest.get("drawing_visual") or {}
    _expect(drawing_visual.get("checked") is True, errors, "expected drawing visual check")
    _expect(drawing_visual.get("found") is True, errors, f"expected drawing visible, got {drawing_visual!r}")
    _expect(recorder.count_committed("yougile_drawing") == 1, errors, "expected one drawing upload")
    return result, errors


async def cancel_during_processing(temp_path: Path) -> tuple[dict[str, Any], list[str]]:
    from tests._intake_harness.excel import fake_excel_export

    request_id = await db.create_request(user_id=USER_ID)
    state = DummyState()
    await state.update_data(**base_order_data(request_id))
    recorder = ServiceRecorder()

    with IntakeServicePatches(
        recorder,
        excel_exporter=fake_excel_export,
        cancel_after_excel=True,
        cancel_request_id=request_id,
    ):
        result = await intake.continue_after_params(USER_ID, state)

    request = await db.get_request(request_id)
    operations = await db.get_operation_log(request_id)
    completed = _completed_stages(operations)

    errors: list[str] = []
    _expect(result == {"status": "cancelled_manual", "request_id": request_id}, errors, f"unexpected cancel result: {result!r}")
    _expect(request is not None and request.get("status") == "cancelled_manual", errors, "expected cancelled_manual request")
    _expect(completed == ["contact", "excel"], errors, f"expected only contact/excel completed, got {completed!r}")
    _expect(recorder.count_attempted("sheets") == 0, errors, "expected no sheets attempt after cancel")
    _expect(recorder.count_attempted("yougile_card") == 0, errors, "expected no YouGile card after cancel")
    return result, errors


async def retry_after_acceptance_gap(temp_path: Path) -> tuple[dict[str, Any], list[str]]:
    from tests._intake_harness.excel import fake_excel_export

    request_id = await db.create_request(user_id=USER_ID)
    state = DummyState()
    await state.update_data(**base_order_data(request_id))
    recorder = ServiceRecorder()

    with IntakeServicePatches(
        recorder,
        excel_exporter=fake_excel_export,
        fail_first_excel_without_pdf=True,
    ):
        first = await intake.continue_after_params(USER_ID, state)
        second = await intake.continue_after_params(USER_ID, state)

    operations = await db.get_operation_log(request_id)
    request = await db.get_request(request_id)
    errors = _assert_completed_acceptance(second, request)
    _expect(first.get("status") == "error", errors, f"expected first status error, got {first!r}")
    _expect(first.get("error_type") == "artifact_acceptance", errors, f"expected artifact_acceptance, got {first!r}")
    _expect(first.get("acceptance_result") == "needs_rework", errors, f"expected needs_rework, got {first!r}")
    _expect(recorder.count_attempted("excel") == 2, errors, "expected two excel attempts")
    _expect(recorder.count_attempted("sheets") == 1, errors, "expected one sheets attempt")
    _expect(recorder.count_attempted("yougile_card") == 1, errors, "expected one YouGile card attempt")
    _expect(recorder.count_attempted("yougile_pdf") == 1, errors, "expected one YouGile PDF attempt")
    _expect(_completed_stages(operations).count("sheets") == 1, errors, "expected one completed sheets operation")
    return {"first": first, "second": second}, errors


def _assert_completed_acceptance(result: dict[str, Any], request: dict[str, Any] | None) -> list[str]:
    errors: list[str] = []
    _expect(result.get("status") == "completed", errors, f"expected completed, got {result!r}")
    _expect(result.get("acceptance_result") == "accepted", errors, f"expected accepted, got {result!r}")
    _expect(request is not None and request.get("status") == "completed", errors, "expected completed request")
    return errors


def _completed_stages(operations: list[dict[str, Any]]) -> list[str]:
    return [str(item["stage"]) for item in operations if item.get("status") == "completed"]


def _expect(condition: bool, errors: list[str], message: str) -> None:
    if not condition:
        errors.append(message)
