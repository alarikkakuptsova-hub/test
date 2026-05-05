import pytest
import pytest_asyncio

from bot import db
from bot.handlers import intake


class DummyState:
    def __init__(self):
        self.data = {}
        self.state = None

    async def update_data(self, **kwargs):
        self.data.update(kwargs)

    async def get_data(self):
        return dict(self.data)

    async def set_state(self, value):
        self.state = value

    async def clear(self):
        self.data.clear()
        self.state = None


@pytest_asyncio.fixture(autouse=True)
async def initialized_db():
    await db.init_memory()
    yield
    await db.close()


@pytest.mark.asyncio
async def test_missing_params_flow(monkeypatch):
    state = DummyState()
    monkeypatch.setattr(
        intake.llm,
        "extract_params",
        lambda text, product_type=None: _async_value(
            {
                "product_type": "Балконы / ограждения",
                "params": {"длина": "2000"},
                "missing": ["высота"],
                "client_name": "ООО Ромашка",
                "client_phone": None,
                "object_name": "ЖК Тест",
                "quantity": "5",
            }
        ),
    )

    result = await intake.start_intake_flow(1, "test", state)

    assert result["status"] == "need_params"
    assert "высота" in result["missing"]


@pytest.mark.asyncio
async def test_unknown_product(monkeypatch):
    state = DummyState()
    monkeypatch.setattr(
        intake.llm,
        "extract_params",
        lambda text, product_type=None: _async_value(
            {
                "product_type": None,
                "params": {},
                "missing": [],
                "client_name": None,
                "client_phone": None,
                "object_name": None,
                "quantity": None,
            }
        ),
    )

    result = await intake.start_intake_flow(1, "нестандартный", state)

    assert result["status"] == "nonstandard"


@pytest.mark.asyncio
async def test_cancel_updates_request_status():
    state = DummyState()
    request_id = await db.create_request(user_id=5, product_type="Балконы / ограждения", status="started")
    await state.update_data(request_id=request_id)

    result = await intake.cancel_flow(state)
    requests = await db.get_requests_for_report(__import__("datetime").date.today(), __import__("datetime").date.today())

    assert result["status"] == "cancelled_manual"
    assert requests[0]["status"] == "cancelled_manual"


@pytest.mark.asyncio
async def test_drawing_without_text_enters_pending_state():
    state = DummyState()

    result = await intake.handle_drawing_without_text(state, "data/temp/file.png")

    assert result["status"] == "pending_drawing"
    assert state.state == intake.IntakeForm.waiting_drawing


@pytest.mark.asyncio
async def test_partial_failure_offers_retry(monkeypatch):
    state = DummyState()
    monkeypatch.setattr(
        intake.llm,
        "extract_params",
        lambda text, product_type=None: _async_value(
            {
                "product_type": "Балконы / ограждения",
                "params": {"длина": "2000"},
                "missing": [],
                "client_name": "ООО Ромашка",
                "client_phone": None,
                "object_name": "ЖК Тест",
                "quantity": "1",
            }
        ),
    )
    monkeypatch.setattr(intake.contacts, "search_contact", lambda name: _async_value(None))
    monkeypatch.setattr(intake.contacts, "create_contact", lambda name, phone: _async_value(9))

    async def fail_excel(*args, **kwargs):
        raise RuntimeError("excel down")

    monkeypatch.setattr(intake.excel, "fill_and_export", fail_excel)

    result = await intake.start_intake_flow(5, "test", state)

    assert result["status"] == "error"
    assert result["error_type"] == "excel"
    assert result["retry_action"] == intake.RETRY_BUTTON_TEXT


async def _async_value(value):
    return value
