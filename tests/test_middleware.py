import time
from types import SimpleNamespace

import pytest

from bot import db
from bot.middleware import FSMTTLMiddleware, WhitelistMiddleware, classify_error_type, error_category_label


class DummyMessage:
    def __init__(self, user_id: int):
        self.from_user = SimpleNamespace(id=user_id)
        self.answers: list[str] = []

    async def answer(self, text: str):
        self.answers.append(text)


class DummyState:
    def __init__(self, data):
        self.data = dict(data)
        self.cleared = False

    async def get_data(self):
        return dict(self.data)

    async def update_data(self, **kwargs):
        self.data.update(kwargs)

    async def clear(self):
        self.cleared = True
        self.data.clear()


@pytest.mark.asyncio
async def test_whitelist_blocks_unknown(monkeypatch):
    middleware = WhitelistMiddleware()
    event = DummyMessage(555)

    async def handler(event, data):
        return "handled"

    monkeypatch.setattr(db, "is_user_allowed", lambda user_id: _async_value(False))

    result = await middleware(handler, event, {})

    assert result is None
    assert event.answers == ["Нет доступа."]


@pytest.mark.asyncio
async def test_whitelist_allows_admin(monkeypatch):
    import bot.middleware as mw
    monkeypatch.setattr(mw.config, "ADMIN_TELEGRAM_ID", 42)
    middleware = WhitelistMiddleware()
    event = DummyMessage(42)

    async def handler(event, data):
        return "handled"

    result = await middleware(handler, event, {})

    assert result == "handled"


@pytest.mark.asyncio
async def test_whitelist_allows_authorized(monkeypatch):
    middleware = WhitelistMiddleware()
    event = DummyMessage(777)

    async def handler(event, data):
        return "handled"

    monkeypatch.setattr(db, "is_user_allowed", lambda user_id: _async_value(True))

    result = await middleware(handler, event, {})

    assert result == "handled"


@pytest.mark.asyncio
async def test_ttl_expired(monkeypatch):
    middleware = FSMTTLMiddleware()
    event = DummyMessage(777)
    state = DummyState({"state_updated_at": time.time() - 1900, "request_id": 42})
    updates = []

    async def handler(event, data):
        return "handled"

    async def fake_update_request(request_id, status, **kwargs):
        updates.append((request_id, status))

    monkeypatch.setattr(db, "update_request", fake_update_request)

    result = await middleware(handler, event, {"state": state})

    assert result is None
    assert state.cleared is True
    assert updates == [(42, "cancelled_timeout")]
    assert event.answers == ["Время ожидания истекло, заявка отменена. Начните снова."]


def test_error_type_classification_groups_specific_failures():
    assert classify_error_type("excel_com_unavailable") == "excel"
    assert classify_error_type("excel_calculator_missing") == "excel"
    assert classify_error_type("llm") == "llm"
    assert classify_error_type("sheets") == "sheets"
    assert classify_error_type("yougile") == "yougile"
    assert classify_error_type("something_else") == "unknown"
    assert error_category_label("excel_com_unavailable") == "Excel"


async def _async_value(value):
    return value
