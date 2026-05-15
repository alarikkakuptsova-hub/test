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


@pytest.mark.asyncio
async def test_failure_summary_groups_by_error_type():
    await db.log_failure(user_id=77, request_id=None, error_type="excel")
    await db.log_failure(user_id=78, request_id=None, error_type="excel")
    await db.log_failure(user_id=79, request_id=None, error_type="llm")

    summary = await db.get_failure_summary(datetime.now() - timedelta(minutes=1))

    assert summary == [
        {"error_type": "excel", "count": 2},
        {"error_type": "llm", "count": 1},
    ]


@pytest.mark.asyncio
async def test_request_draft_roundtrip_preserves_params_and_order_meta():
    request_id = await db.create_request(user_id=10, product_type="Балконы")

    await db.save_request_draft(
        request_id=request_id,
        user_id=10,
        product_type="Ограждения для застеклённых лоджий",
        params={"длина": "2000", "цвет": "9005"},
        order_meta={"client_name": "ООО Ромашка", "delivery_city": "Хабаровск"},
        drawing_path="data/temp/drawing.pdf",
    )

    draft = await db.get_request_draft(request_id)

    assert draft is not None
    assert draft["request_id"] == request_id
    assert draft["status"] == "draft"
    assert draft["params"] == {"длина": "2000", "цвет": "9005"}
    assert draft["order_meta"] == {"client_name": "ООО Ромашка", "delivery_city": "Хабаровск"}
    assert draft["drawing_path"] == "data/temp/drawing.pdf"

    await db.update_request_draft_status(request_id, "completed")

    updated = await db.get_request_draft(request_id)

    assert updated is not None
    assert updated["status"] == "completed"


@pytest.mark.asyncio
async def test_get_latest_request_draft_ignores_completed():
    first_id = await db.create_request(user_id=10, product_type="Р‘Р°Р»РєРѕРЅС‹")
    second_id = await db.create_request(user_id=10, product_type="Р‘Р°Р»РєРѕРЅС‹")
    await db.save_request_draft(first_id, 10, "Р‘Р°Р»РєРѕРЅС‹", {"a": "1"}, {}, status="draft")
    await db.save_request_draft(second_id, 10, "Р‘Р°Р»РєРѕРЅС‹", {"a": "2"}, {}, status="draft")
    await db.update_request_draft_status(second_id, "completed")

    draft = await db.get_latest_request_draft(10)

    assert draft is not None
    assert draft["request_id"] == first_id


@pytest.mark.asyncio
async def test_get_latest_request_draft_ignores_cancelled():
    request_id = await db.create_request(user_id=10, product_type="Балконы")
    await db.save_request_draft(request_id, 10, "Балконы", {"a": "1"}, {}, status="draft")
    await db.update_request_draft_status(request_id, "cancelled")

    draft = await db.get_latest_request_draft(10)

    assert draft is None


@pytest.mark.asyncio
async def test_operation_log_is_append_only_and_tracks_completed_stages():
    request_id = await db.create_request(user_id=10, product_type="Балконы")

    first_id = await db.log_operation(request_id, "excel", "failed")
    second_id = await db.log_operation(request_id, "excel", "completed")
    third_id = await db.log_operation(request_id, "yougile", "completed", external_id="task-123")

    operations = await db.get_operation_log(request_id)
    completed = await db.get_completed_operation_stages(request_id)

    assert [item["id"] for item in operations] == [first_id, second_id, third_id]
    assert [item["status"] for item in operations] == ["failed", "completed", "completed"]
    assert operations[2]["external_id"] == "task-123"
    assert completed == {"excel", "yougile"}


@pytest.mark.asyncio
async def test_latest_completed_operation_returns_newest_external_id():
    request_id = await db.create_request(user_id=10, product_type="Р‘Р°Р»РєРѕРЅС‹")

    await db.log_operation(request_id, "yougile_card", "failed")
    await db.log_operation(request_id, "yougile_card", "completed", external_id="task-old")
    await db.log_operation(request_id, "yougile_card", "completed", external_id="task-new")

    operation = await db.get_latest_completed_operation(request_id, "yougile_card")

    assert operation is not None
    assert operation["external_id"] == "task-new"
