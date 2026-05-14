from pathlib import Path

import pytest
import pytest_asyncio

from bot import db
from bot.handlers import intake


def _write_valid_pdf(path: Path, text: str = "test offer") -> None:
    if intake.drawing_selector.fitz is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF-1.4 renderer-unavailable-fallback")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = intake.drawing_selector.fitz.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text)
        doc.save(path)
    finally:
        doc.close()


def _fake_fitz_renderer(width: int = 100, height: int = 100):
    class FakePixmap:
        def __init__(self):
            self.width = width
            self.height = height
            self.samples = b"\xff\xff\xff" * width * height

    class FakePage:
        def insert_text(self, *args, **kwargs):
            return None

        def get_pixmap(self, *args, **kwargs):
            return FakePixmap()

    class FakeDoc:
        page_count = 1

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def load_page(self, index):
            return FakePage()

        def new_page(self):
            return FakePage()

        def save(self, path):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(b"%PDF-1.4 fake-rendered")

        def close(self):
            return None

    class FakeFitz:
        class Matrix:
            def __init__(self, *_args):
                pass

        @staticmethod
        def open(_path=None):
            return FakeDoc()

    return FakeFitz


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
async def test_e2e_text_to_offer_with_mocked_external_writes(monkeypatch):
    state = DummyState()
    calls = []

    monkeypatch.setattr(intake.drawing_selector, "fitz", _fake_fitz_renderer())
    monkeypatch.setattr(intake.contacts, "search_contact", lambda name: _async_value(None))
    monkeypatch.setattr(intake.contacts, "create_contact", lambda name, phone: _async_value(101))
    monkeypatch.setattr(
        intake.excel,
        "check_excel_available",
        lambda product_type: intake.excel.ExcelAvailability(True),
    )

    async def fake_fill_and_export(product_type, params, drawing_path, output_pdf, order_meta):
        calls.append(("excel", product_type, dict(params), dict(order_meta)))
        _write_valid_pdf(Path(output_pdf))

    async def fake_write_kp_date(object_name, contact_name, product_type, params, delivery_city, request_id=None):
        calls.append(("sheets", object_name, contact_name, product_type, dict(params), delivery_city, request_id))
        return 12

    async def fake_create_card(product_type, contact_name, object_name, params):
        calls.append(("yougile_card", product_type, contact_name, object_name, dict(params)))
        return "task-123"

    async def fake_attach_offer_pdf(task_id, pdf_path):
        calls.append(("yougile_pdf", task_id, Path(pdf_path).name))
        return "https://example.test/kp.pdf"

    monkeypatch.setattr(intake.excel, "fill_and_export", fake_fill_and_export)
    monkeypatch.setattr(intake.sheets, "write_kp_date", fake_write_kp_date)
    monkeypatch.setattr(intake.yougile, "create_card", fake_create_card)
    monkeypatch.setattr(intake.yougile, "attach_offer_pdf", fake_attach_offer_pdf)

    text = (
        "Тип продукта: Короба кондиционеров. Объект: ЖК Тест. "
        "Клиент: ООО Ромашка. Телефон: 79991234567. Количество: 2. "
        "Желаемая дата поставки: 20.05.2026. Город поставки: Хабаровск. "
        "Ширина: 900. Высота: 600. Глубина: 550. Цвет: графит. "
        "Тип короба: без удлинителя. Толщина кассеты: 0,8."
    )

    confirmation = await intake.start_intake_flow(5, text, state)
    result = await intake.continue_after_params(5, state)
    request_id = confirmation["summary"] and result["request_id"]
    operations = await db.get_operation_log(request_id)

    assert confirmation["status"] == "confirm_order"
    assert result["status"] == "completed"
    assert result["row"] == 12
    assert result["yougile_task_id"] == "task-123"
    assert [call[0] for call in calls] == ["excel", "sheets", "yougile_card", "yougile_pdf"]
    assert [(item["stage"], item["status"]) for item in operations] == [
        ("contact", "completed"),
        ("excel", "completed"),
        ("sheets", "completed"),
        ("yougile_card", "completed"),
        ("yougile_pdf", "completed"),
    ]


async def _async_value(value):
    return value
