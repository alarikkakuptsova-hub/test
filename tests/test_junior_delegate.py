from __future__ import annotations

import json
from pathlib import Path

from scripts.junior.ollama_client import OllamaSettings
from scripts.junior.patch_safety import check_patch_safety
from scripts.junior.response import parse_junior_response
from scripts.junior.task_packet import build_task_packet


def test_patch_safety_accepts_allowed_file() -> None:
    patch = """diff --git a/bot/config.py b/bot/config.py
--- a/bot/config.py
+++ b/bot/config.py
@@ -1 +1,2 @@
 from pydantic_settings import BaseSettings
+# example
"""

    result = check_patch_safety(patch, ["bot/config.py"])

    assert result.ok
    assert result.changed_files == ["bot/config.py"]


def test_patch_safety_rejects_env_file() -> None:
    patch = """diff --git a/.env b/.env
--- a/.env
+++ b/.env
@@ -1 +1,2 @@
BOT_TOKEN=example
+PRIVATE_TOKEN=secret
"""

    result = check_patch_safety(patch, ["**/*"])

    assert not result.ok
    assert "denied path changed: .env" in result.errors


def test_patch_safety_rejects_outside_allow_list() -> None:
    patch = """diff --git a/bot/main.py b/bot/main.py
--- a/bot/main.py
+++ b/bot/main.py
@@ -1 +1,2 @@
 import asyncio
+VALUE = 1
"""

    result = check_patch_safety(patch, ["tests/**"])

    assert not result.ok
    assert "path is outside allow-list: bot/main.py" in result.errors


def test_parse_junior_response_accepts_json_object() -> None:
    response = parse_junior_response(
        json.dumps(
            {
                "summary": "updated config",
                "changed_files": ["bot/config.py"],
                "patch": "diff --git a/bot/config.py b/bot/config.py\n",
                "tests": ["pytest tests/test_bootstrap.py"],
                "risks": [],
            }
        )
    )

    assert response.summary == "updated config"
    assert response.changed_files == ["bot/config.py"]
    assert response.tests == ["pytest tests/test_bootstrap.py"]


def test_parse_junior_response_extracts_json_from_model_text() -> None:
    response = parse_junior_response(
        'Here is the JSON:\n{"summary":"ok","changed_files":["docs/a.md"],'
        '"patch":"diff --git a/docs/a.md b/docs/a.md\\n","tests":[],"risks":[]}'
    )

    assert response.summary == "ok"
    assert response.changed_files == ["docs/a.md"]


def test_ollama_settings_default_to_existing_local_model() -> None:
    settings = OllamaSettings()

    assert settings.base_url == "http://localhost:11434"
    assert settings.model == "qwen2.5:7b"


def test_task_packet_includes_context_file(tmp_path: Path) -> None:
    context = tmp_path / "sample.py"
    context.write_text("VALUE = 1\n", encoding="utf-8")

    packet = build_task_packet(
        task_text="Add a test.",
        allow_patterns=["tests/**"],
        context_paths=[context],
        tests=["pytest tests"],
    )

    assert "Add a test." in packet.prompt
    assert "You are Sagan, the junior coding worker" in packet.prompt
    assert "Your output is advisory until the senior developer reviews it." in packet.prompt
    assert "Do not propose implementation drafts for product/orchestrator core files" in packet.prompt
    assert "pytest tests" in packet.prompt
    assert "VALUE = 1" in packet.prompt
    assert context.as_posix() in packet.context_files
