from datetime import datetime, timedelta

import pytest
import pytest_asyncio

from bot import db


@pytest_asyncio.fixture(autouse=True)
async def initialized_db():
    await db.init_memory()
    yield
    await db.close()


@pytest.mark.asyncio
async def test_user_whitelist():
    telegram_id = 12345

    assert await db.is_user_allowed(telegram_id) is False

    await db.add_user(telegram_id, "Alice")
    assert await db.is_user_allowed(telegram_id) is True

    await db.remove_user(telegram_id)
    assert await db.is_user_allowed(telegram_id) is False


@pytest.mark.asyncio
async def test_request_lifecycle():
    request_id = await db.create_request(user_id=10, product_type="windows")
    await db.update_request(request_id, "completed")

    requests = await db.get_requests_for_report(
        date_from=datetime.now().date(),
        date_to=datetime.now().date(),
    )

    assert len(requests) == 1
    assert requests[0]["id"] == request_id
    assert requests[0]["status"] == "completed"
    assert requests[0]["completed_at"] is not None


@pytest.mark.asyncio
async def test_failure_recovery():
    failure_id = await db.log_failure(user_id=77, request_id=None, error_type="network")
    failures = await db.get_unrecovered_failures(datetime.now() - timedelta(minutes=1))

    assert [item["id"] for item in failures] == [failure_id]

    await db.mark_recovered(failure_id)
    failures = await db.get_unrecovered_failures(datetime.now() - timedelta(minutes=1))

    assert failures == []
