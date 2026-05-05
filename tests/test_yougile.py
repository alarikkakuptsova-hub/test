import pytest

from bot.services import yougile


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        return None

    async def json(self):
        return self.payload


class FakeSession:
    def __init__(self):
        self.closed = False
        self.calls = []

    def post(self, url, json):
        self.calls.append((url, json))
        return FakeResponse({"id": "task-123"})


@pytest.mark.asyncio
async def test_create_card_uses_product_column_map(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(yougile, "_get_session", lambda: session)

    task_id = await yougile.create_card("Балконы / ограждения", "ООО Ромашка", "ЖК Тест", {"длина": "2м"})

    assert task_id == "task-123"
    assert session.calls[0][1]["columnId"] == yougile.COLUMN_MAP["Балконы / ограждения"]
    assert session.calls[0][1]["title"] == "ЖК Тест — Балконы / ограждения"


@pytest.mark.asyncio
async def test_create_manager_task_uses_manager_column(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(yougile, "_get_session", lambda: session)

    task_id = await yougile.create_manager_task("ООО Ромашка", "Реечные фасады")

    assert task_id == "task-123"
    assert session.calls[0][1]["columnId"] == yougile.MANAGER_COLUMN_ID


def test_api_key_not_logged_or_returned():
    description = yougile._build_description("ООО Ромашка", "Реечные фасады", {"длина": "2м"})

    assert "Bearer" not in description
    assert "YOUGILE_API_KEY" not in description


def test_get_session_reuses_singleton(monkeypatch):
    created = []

    class SessionFactory(FakeSession):
        def __init__(self, **kwargs):
            super().__init__()
            created.append(kwargs)

    monkeypatch.setattr(yougile.aiohttp, "ClientSession", SessionFactory)
    yougile._session = None

    session_a = yougile._get_session()
    session_b = yougile._get_session()

    assert session_a is session_b
    assert len(created) == 1
