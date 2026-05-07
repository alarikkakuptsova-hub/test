import json
import logging

from bot.structured_logs import elapsed_ms, log_event


def test_log_event_emits_json_payload(caplog):
    with caplog.at_level(logging.INFO, logger="bot.structured"):
        log_event(
            request_id=12,
            manager_id=34,
            product_id="balconies",
            stage="llm",
            result="success",
            duration_ms=56,
            fields_found=["product_type"],
            fields_missing=["delivery_city"],
        )

    payload = json.loads(caplog.records[0].message)

    assert payload == {
        "duration_ms": 56,
        "fields_found": ["product_type"],
        "fields_missing": ["delivery_city"],
        "manager_id": 34,
        "product_id": "balconies",
        "request_id": 12,
        "result": "success",
        "stage": "llm",
    }


def test_elapsed_ms_never_returns_negative_value():
    assert elapsed_ms(10.0, 9.0) == 0
    assert elapsed_ms(10.0, 10.1234) == 123
