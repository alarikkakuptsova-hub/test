from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


class JuniorClientError(RuntimeError):
    """Raised when the junior provider cannot return a usable response."""


@dataclass(frozen=True)
class JuniorResponse:
    summary: str
    changed_files: list[str]
    patch: str
    tests: list[str]
    risks: list[str]
    raw: dict[str, Any]


def parse_junior_response(content: str) -> JuniorResponse:
    try:
        raw = json.loads(_strip_json_fence(content))
    except json.JSONDecodeError as exc:
        try:
            raw = json.loads(_extract_json_object(content))
        except json.JSONDecodeError:
            raise JuniorClientError("Junior response is not valid JSON") from exc

    patch = raw.get("patch")
    if not isinstance(patch, str) or not patch.strip():
        raise JuniorClientError("Junior response does not contain a non-empty patch")

    return JuniorResponse(
        summary=_string_value(raw.get("summary")),
        changed_files=_string_list(raw.get("changed_files")),
        patch=patch,
        tests=_string_list(raw.get("tests")),
        risks=_string_list(raw.get("risks")),
        raw=raw,
    )


def _strip_json_fence(content: str) -> str:
    stripped = content.strip()
    if stripped.startswith("```json") and stripped.endswith("```"):
        return stripped.removeprefix("```json").removesuffix("```").strip()
    if stripped.startswith("```") and stripped.endswith("```"):
        return stripped.removeprefix("```").removesuffix("```").strip()
    return stripped


def _extract_json_object(content: str) -> str:
    start = content.find("{")
    end = content.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return content
    return content[start : end + 1]


def _string_value(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]
