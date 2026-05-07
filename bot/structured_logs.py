from __future__ import annotations

import json
import logging
from typing import Any


logger = logging.getLogger("bot.structured")


def log_event(
    *,
    request_id: int | str | None,
    manager_id: int | str | None = None,
    product_id: str | None = None,
    stage: str,
    result: str,
    duration_ms: int | None = None,
    error_type: str | None = None,
    fields_found: list[str] | None = None,
    fields_missing: list[str] | None = None,
    **extra: Any,
) -> None:
    payload: dict[str, Any] = {
        "request_id": request_id,
        "manager_id": manager_id,
        "product_id": product_id,
        "stage": stage,
        "result": result,
    }
    if duration_ms is not None:
        payload["duration_ms"] = duration_ms
    if error_type is not None:
        payload["error_type"] = error_type
    if fields_found is not None:
        payload["fields_found"] = fields_found
    if fields_missing is not None:
        payload["fields_missing"] = fields_missing
    for key, value in extra.items():
        if value is not None:
            payload[key] = value

    logger.info(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def elapsed_ms(started_at: float, finished_at: float) -> int:
    return max(0, round((finished_at - started_at) * 1000))
