from pathlib import Path
from datetime import datetime, timezone

import pytest

from bot.services import yougile


class FakeContent:
    def __init__(self, chunks):
        self.chunks = chunks

    async def iter_chunked(self, size):
        for chunk in self.chunks:
            yield chunk


class FakeResponse:
    def __init__(self, payload=None, chunks=None):
        self.payload = payload
        self.content = FakeContent(chunks or [])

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

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/tasks"):
            return FakeResponse(
                {
                    "items": [
                        {
                            "id": "calc-1",
                            "title": "Балконные ограждения (застекленные лоджии)",
                            "updatedAt": "2026-05-06T01:00:00Z",
                            "description": "",
                            "files": [
                                {
                                    "name": "calc.xlsx",
                                    "fullUrl": "https://yougile.com/files/calc.xlsx",
                                    "updatedAt": "2026-05-06T02:00:00Z",
                                }
                            ],
                        }
                    ]
                }
            )
        if url == "https://yougile.com/files/calc.xlsx":
            return FakeResponse(chunks=[b"excel-binary"])
        return FakeResponse({"id": "task-123", "description": "Старое описание"})

    def put(self, url, **kwargs):
        self.calls.append((url, kwargs))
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
    assert session.calls[0][1]["json"]["columnId"] == yougile.COLUMN_MAP[yougile.PRODUCT_BALCONIES]
    assert session.calls[0][1]["json"]["title"] == f"ЖК Тест — {yougile.PRODUCT_BALCONIES}"


@pytest.mark.asyncio
async def test_create_smoke_passage_card_uses_balcony_column(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(yougile, "_get_session", lambda: session)

    await yougile.create_card(
        yougile.PRODUCT_SMOKE_PASSAGES,
        "ООО Ромашка",
        "ЖК Тест",
        {"длина": "4500"},
    )

    assert session.calls[0][1]["json"]["columnId"] == yougile.COLUMN_MAP[yougile.PRODUCT_BALCONIES]
    assert session.calls[0][1]["json"]["title"] == f"ЖК Тест — {yougile.PRODUCT_SMOKE_PASSAGES}"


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
        assert session.calls[1][1]["json"]["text"] == "КП: test-yougile-offer.pdf"
        assert "test-yougile-offer.pdf" in session.calls[1][1]["json"]["textHtml"]
        assert 'href="https://yougile.com/user-data/test/request.pdf"' in session.calls[1][1]["json"]["textHtml"]
        assert "КП: https://yougile.com/user-data" not in session.calls[1][1]["json"]["text"]
        assert session.calls[2][0].endswith("/tasks/task-123")
        assert session.calls[3][0].endswith("/tasks/task-123")
        assert "КП:" in session.calls[3][1]["json"]["description"]
        assert "test-yougile-offer.pdf" in session.calls[3][1]["json"]["description"]
        assert 'href="https://yougile.com/user-data/test/request.pdf"' in session.calls[3][1]["json"]["description"]
        assert "КП: https://yougile.com/user-data" not in session.calls[3][1]["json"]["description"]
    finally:
        if pdf_path.exists():
            pdf_path.unlink()


@pytest.mark.asyncio
async def test_attach_drawing_uploads_file_and_posts_chat_message(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(yougile, "_get_session", lambda: session)
    drawing_path = Path.cwd() / "data" / "temp" / "test-drawing.png"
    drawing_path.parent.mkdir(parents=True, exist_ok=True)
    drawing_path.write_bytes(b"png")

    try:
        full_url = await yougile.attach_drawing("task-123", str(drawing_path))

        assert full_url == "https://yougile.com/user-data/test/request.pdf"
        assert session.calls[1][1]["json"]["label"] == "Чертёж"
        assert session.calls[1][1]["json"]["text"] == "Чертёж: test-drawing.png"
        assert "test-drawing.png" in session.calls[1][1]["json"]["textHtml"]
        assert 'href="https://yougile.com/user-data/test/request.pdf"' in session.calls[1][1]["json"]["textHtml"]
        assert "Чертёж: https://yougile.com/user-data" not in session.calls[1][1]["json"]["text"]
        assert "Чертёж:" in session.calls[3][1]["json"]["description"]
        assert "test-drawing.png" in session.calls[3][1]["json"]["description"]
        assert 'href="https://yougile.com/user-data/test/request.pdf"' in session.calls[3][1]["json"]["description"]
        assert "Чертёж: https://yougile.com/user-data" not in session.calls[3][1]["json"]["description"]
    finally:
        if drawing_path.exists():
            drawing_path.unlink()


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


def test_select_calculator_file_prefers_structured_match():
    task = {
        "files": [
            {
                "name": "other.xlsx",
                "fullUrl": "https://yougile.com/files/other.xlsx",
                "updatedAt": "2026-05-05T00:00:00Z",
            },
            {
                "name": "target.xlsx",
                "fullUrl": "https://yougile.com/files/target.xlsx",
                "updatedAt": "2026-05-06T00:00:00Z",
            },
        ]
    }

    selected = yougile._select_calculator_file(task, "target.xlsx")

    assert selected is not None
    assert selected["download_url"] == "https://yougile.com/files/target.xlsx"


def test_select_calculator_file_falls_back_to_description_links():
    task = {
        "description": "Актуальный файл: https://ru.yougile.com/files/Calculator%20v2.xlsx",
        "updatedAt": "2026-05-06T00:00:00Z",
    }

    selected = yougile._select_calculator_file(task, "Calculator v2.xlsx")

    assert selected is not None
    assert selected["download_url"] == "https://ru.yougile.com/files/Calculator%20v2.xlsx"
    assert selected["updated_at"] is None


def test_build_drawing_selection_notes_includes_source_page_and_confidence():
    notes = yougile._build_drawing_selection_notes(
        {
            "source_filename": "drawings.pdf",
            "source_page": 2,
            "confidence": "high",
            "reason": "Selected page 2 for Короба кондиционеров.",
        }
    )

    assert notes == [
        "Чертёж выбран: drawings.pdf, страница 2",
        "Чертёж уверенность: high",
        "Чертёж причина выбора: Selected page 2 for Короба кондиционеров.",
    ]


def test_parse_datetime_supports_iso_and_epoch_ms():
    parsed_iso = yougile._parse_datetime("2026-05-06T10:00:00Z")
    parsed_ms = yougile._parse_datetime(1_778_064_000_000)

    assert parsed_iso == datetime(2026, 5, 6, 10, 0, tzinfo=timezone.utc)
    assert parsed_ms == datetime.fromtimestamp(1_778_064_000, tz=timezone.utc)


@pytest.mark.asyncio
async def test_sync_calculator_file_downloads_when_remote_is_newer(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(yougile, "_get_session", lambda: session)
    local_dir = Path("tests_artifacts/yougile-sync")
    local_dir.mkdir(parents=True, exist_ok=True)
    local_file = local_dir / "calc.xlsx"
    local_file.write_bytes(b"old")
    old_ts = datetime(2026, 5, 5, 0, 0, tzinfo=timezone.utc).timestamp()
    local_file.touch()
    import os
    os.utime(local_file, (old_ts, old_ts))

    result = await yougile.sync_calculator_file(local_file, yougile.PRODUCT_BALCONIES)

    assert result["updated"] is True
    assert local_file.read_bytes() == b"excel-binary"
    assert any(call[0].endswith("/tasks") for call in session.calls)
    assert any(call[0] == "https://yougile.com/files/calc.xlsx" for call in session.calls)
    if local_file.exists():
        local_file.unlink()
