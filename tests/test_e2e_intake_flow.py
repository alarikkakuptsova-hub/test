import pytest
import pytest_asyncio

from bot import db
from bot.handlers import intake
from tests._intake_harness.bot_session import DummyState, async_value
from tests._intake_harness.excel import fake_excel_export
from tests._intake_harness.services import IntakeServicePatches, ServiceRecorder


@pytest_asyncio.fixture(autouse=True)
async def initialized_db():
    await db.init_memory()
    yield
    await db.close()


@pytest.mark.asyncio
async def test_e2e_text_to_offer_with_mocked_external_writes(monkeypatch, fake_fitz_renderer):
    state = DummyState()
    recorder = ServiceRecorder()

    monkeypatch.setattr(intake.drawing_selector, "fitz", fake_fitz_renderer())
    monkeypatch.setattr(intake.contacts, "search_contact", lambda name: async_value(None))

    text = (
        "Тип продукта: Короба кондиционеров. Объект: ЖК Тест. "
        "Клиент: ООО Ромашка. Телефон: 79991234567. Количество: 2. "
        "Желаемая дата поставки: 20.05.2026. Город поставки: Хабаровск. "
        "Ширина: 900. Высота: 600. Глубина: 550. Цвет: графит. "
        "Тип короба: без удлинителя. Толщина кассеты: 0,8."
    )

    confirmation = await intake.start_intake_flow(5, text, state)
    with IntakeServicePatches(recorder, excel_exporter=fake_excel_export):
        result = await intake.continue_after_params(5, state)
    request_id = confirmation["summary"] and result["request_id"]
    operations = await db.get_operation_log(request_id)

    assert confirmation["status"] == "confirm_order"
    assert result["status"] == "completed"
    assert result["row"] == 12
    assert result["yougile_task_id"] == "task-123"
    assert [call.stage for call in recorder.committed() if call.stage != "contact"] == [
        "excel",
        "sheets",
        "yougile_card",
        "yougile_pdf",
    ]
    assert [(item["stage"], item["status"]) for item in operations] == [
        ("contact", "completed"),
        ("excel", "completed"),
        ("sheets", "completed"),
        ("yougile_card", "completed"),
        ("yougile_pdf", "completed"),
    ]
