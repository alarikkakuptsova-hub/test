from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from bot.handlers import intake


@dataclass
class ServiceCall:
    stage: str
    action: str
    committed: bool = True
    external_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class ServiceRecorder:
    calls: list[ServiceCall] = field(default_factory=list)

    def record(
        self,
        stage: str,
        action: str,
        *,
        committed: bool = True,
        external_id: str | None = None,
        **payload: Any,
    ) -> None:
        self.calls.append(
            ServiceCall(
                stage=stage,
                action=action,
                committed=committed,
                external_id=external_id,
                payload=payload,
            )
        )

    def committed(self, stage: str | None = None) -> list[ServiceCall]:
        return [
            call
            for call in self.calls
            if call.committed and (stage is None or call.stage == stage)
        ]

    def attempted(self, stage: str | None = None) -> list[ServiceCall]:
        return [call for call in self.calls if stage is None or call.stage == stage]

    def count_committed(self, stage: str) -> int:
        return len(self.committed(stage))

    def count_attempted(self, stage: str) -> int:
        return len(self.attempted(stage))


class IntakeServicePatches:
    def __init__(
        self,
        recorder: ServiceRecorder,
        *,
        excel_exporter: Callable[[str | Path, str | None], None],
        cancel_after_excel: bool = False,
        cancel_request_id: int | None = None,
        fail_first_excel_without_pdf: bool = False,
    ) -> None:
        self.recorder = recorder
        self.excel_exporter = excel_exporter
        self.cancel_after_excel = cancel_after_excel
        self.cancel_request_id = cancel_request_id
        self.fail_first_excel_without_pdf = fail_first_excel_without_pdf
        self._patches: list[Any] = []
        self._excel_attempts = 0

    def __enter__(self) -> "IntakeServicePatches":
        self._patches = [
            patch.object(intake.contacts, "search_contact", self._search_contact),
            patch.object(intake.contacts, "create_contact", self._create_contact),
            patch.object(intake.excel, "check_excel_available", self._check_excel_available),
            patch.object(intake.excel, "fill_and_export", self._fill_and_export),
            patch.object(intake.sheets, "write_kp_date", self._write_kp_date),
            patch.object(intake.yougile, "create_card", self._create_card),
            patch.object(intake.yougile, "attach_offer_pdf", self._attach_offer_pdf),
            patch.object(intake.yougile, "attach_drawing", self._attach_drawing),
            patch.object(intake.yougile, "append_drawing_selection", self._append_drawing_selection),
        ]
        for item in self._patches:
            item.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        for item in reversed(self._patches):
            item.stop()
        self._patches = []

    async def _search_contact(self, name: str) -> dict[str, Any]:
        self.recorder.record("contact", "search", external_id="9", name=name)
        return {"id": 9}

    async def _create_contact(self, name: str, phone: str | None) -> int:
        self.recorder.record("contact", "create", external_id="9", name=name, phone=phone)
        return 9

    def _check_excel_available(self, product_type: str):
        return intake.excel.ExcelAvailability(True)

    async def _fill_and_export(
        self,
        product_type: str,
        params: dict[str, Any],
        drawing_path: str | None,
        output_pdf: str,
        order_meta: dict[str, Any],
    ) -> None:
        self._excel_attempts += 1
        self.recorder.record(
            "excel",
            "fill_and_export",
            output_pdf=output_pdf,
            drawing_path=drawing_path,
            attempt=self._excel_attempts,
        )
        if self.fail_first_excel_without_pdf and self._excel_attempts == 1:
            return
        self.excel_exporter(output_pdf, drawing_path)
        if self.cancel_after_excel:
            self.recorder.record("cancel", "after_excel", committed=False, request_id=self.cancel_request_id)
            if self.cancel_request_id is not None:
                await intake.db.update_request(int(self.cancel_request_id), "cancelled_manual", product_type=product_type)

    async def _write_kp_date(
        self,
        object_name: str,
        contact_name: str,
        product_type: str,
        params: dict[str, Any],
        delivery_city: str | None,
        request_id: int | None = None,
    ) -> int:
        self.recorder.record("sheets", "append_row", external_id="12", request_id=str(request_id))
        return 12

    async def _create_card(
        self,
        product_type: str,
        contact_name: str,
        object_name: str,
        params: dict[str, Any],
    ) -> str:
        self.recorder.record("yougile_card", "create_card", external_id="task-123")
        return "task-123"

    async def _attach_offer_pdf(self, task_id: str, pdf_path: str) -> str:
        self.recorder.record(
            "yougile_pdf",
            "attach_offer_pdf",
            external_id="https://example.test/kp.pdf",
            task_id=task_id,
            pdf_path=pdf_path,
        )
        return "https://example.test/kp.pdf"

    async def _attach_drawing(self, task_id: str, drawing_path: str) -> str:
        self.recorder.record(
            "yougile_drawing",
            "attach_drawing",
            external_id="https://example.test/drawing.png",
            task_id=task_id,
            drawing_path=drawing_path,
        )
        return "https://example.test/drawing.png"

    async def _append_drawing_selection(self, task_id: str, drawing_selection: dict[str, Any]) -> str:
        self.recorder.record(
            "yougile_drawing_selection",
            "append_drawing_selection",
            external_id=task_id,
            task_id=task_id,
        )
        return task_id
