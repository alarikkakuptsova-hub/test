from pathlib import Path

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

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/upload-file"):
            return FakeResponse(
                {
                    "result": "ok",
                    "url": "/user-data/test/request.pdf",
                    "fullUrl": "https://yougile.com/user-data/test/request.pdf",
                }
            )
        if "/messages" in url:
            return FakeResponse({"id": 1234567890})
        return FakeResponse({"id": "task-123"})


@pytest.mark.asyncio
async def test_create_card_uses_product_column_map(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(yougile, "_get_session", lambda: session)

    task_id = await yougile.create_card(
        "Балконы / ограждения",
        "ООО Ромашка",
        "ЖК Тест",
        {"длина": "2м"},
    )

    assert task_id == "task-123"
    assert session.calls[0][1]["json"]["columnId"] == yougile.COLUMN_MAP["Балконы / ограждения"]
    assert session.calls[0][1]["json"]["title"] == "ЖК Тест — Балконы / ограждения"


@pytest.mark.asyncio
async def test_create_manager_task_uses_manager_column(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(yougile, "_get_session", lambda: session)

    task_id = await yougile.create_manager_task("ООО Ромашка", "Реечные фасады")

    assert task_id == "task-123"
    assert session.calls[0][1]["json"]["columnId"] == yougile.MANAGER_COLUMN_ID


@pytest.mark.asyncio
async def test_attach_offer_pdf_uploads_file_and_posts_chat_message(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(yougile, "_get_session", lambda: session)
    pdf_path = Path.cwd() / "data" / "temp" / "test-yougile-offer.pdf"
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.write_bytes(b"%PDF-1.4 test")

    try:
        full_url = await yougile.attach_offer_pdf("task-123", str(pdf_path))

        assert full_url == "https://yougile.com/user-data/test/request.pdf"
        assert session.calls[0][0].endswith("/upload-file")
        assert "/chats/task-123/messages" in session.calls[1][0]
        assert session.calls[1][1]["json"]["label"] == "КП"
        assert "test-yougile-offer.pdf" in session.calls[1][1]["json"]["textHtml"]
    finally:
        if pdf_path.exists():
            pdf_path.unlink()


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
    assert "Authorization" in created[0]["headers"]
