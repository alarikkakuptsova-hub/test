from __future__ import annotations

import json
import os
import stat
import time

from scripts import install_auto_orchestrator_hook
from scripts import local_model_quality
from scripts import auto_orchestrator
from scripts import orchestrator_gate
from scripts import pre_deploy_qa


def test_orchestrator_failure_registry_tracks_live_regressions() -> None:
    registry_text = open("docs/orchestrator-failure-registry.md", encoding="utf-8").read()

    required_markers = (
        "ORCH-2026-05-18-002",
        "test_ac_boxes_confirmation_sends_size_illustration",
        "ORCH-2026-05-18-003",
        "test_retry_button_restores_latest_draft_after_restart",
        "ORCH-2026-05-18-004",
        "GOOGLE_SERVICE_ACCOUNT_JSON=credentials/google-service-account.json",
        "ORCH-2026-05-18-005",
        "BOT_TOKEN",
        "ORCH-2026-05-18-006",
        "test_ac_boxes_missing_defaults_variant_to_extension_and_notifies_manager",
        "test_ac_boxes_default_variant_notice_is_sent_with_html",
        "ORCH-2026-05-18-007",
        "test_ac_boxes_missing_prompt_without_extension_button_accepts_variant",
        "test_ac_boxes_initial_missing_prompt_shows_without_extension_button",
        "ORCH-2026-05-18-008",
        "test_ac_boxes_ordered_dimensions_answer_fills_width_height_depth",
        "ORCH-2026-05-18-009",
        "test_answer_missing_param_does_not_treat_company_as_city",
        "Do not invite or run a live Telegram test until `python scripts/orchestrator_gate.py`",
    )
    for marker in required_markers:
        assert marker in registry_text


def test_pre_deploy_qa_runs_orchestrator_rehearsal_and_llm_quality_before_full_suite(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return type("Completed", (), {"returncode": 0})()

    monkeypatch.setattr(pre_deploy_qa.subprocess, "run", fake_run)
    monkeypatch.setattr(pre_deploy_qa, "check_documentation_freshness", lambda: [])

    result = pre_deploy_qa.main()

    assert result == 0
    assert commands == [
        [pre_deploy_qa.sys.executable, "scripts/skill_contract_qa.py"],
        [pre_deploy_qa.sys.executable, "scripts/orchestrator_gate.py"],
        [pre_deploy_qa.sys.executable, "scripts/intake_flow_rehearsal.py"],
        [pre_deploy_qa.sys.executable, "scripts/llm_quality.py"],
        [pre_deploy_qa.sys.executable, "-m", "pytest", "--basetemp=tests_artifacts/pre-deploy", "tests"],
    ]


def test_pre_deploy_qa_stops_when_llm_quality_fails(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return_code = 7 if command[1] == "scripts/llm_quality.py" else 0
        return type("Completed", (), {"returncode": return_code})()

    monkeypatch.setattr(pre_deploy_qa.subprocess, "run", fake_run)
    monkeypatch.setattr(pre_deploy_qa, "check_documentation_freshness", lambda: [])

    result = pre_deploy_qa.main()

    assert result == 7
    assert commands == [
        [pre_deploy_qa.sys.executable, "scripts/skill_contract_qa.py"],
        [pre_deploy_qa.sys.executable, "scripts/orchestrator_gate.py"],
        [pre_deploy_qa.sys.executable, "scripts/intake_flow_rehearsal.py"],
        [pre_deploy_qa.sys.executable, "scripts/llm_quality.py"],
    ]


def test_pre_deploy_qa_stops_when_skill_contract_qa_fails(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return type("Completed", (), {"returncode": 8})()

    monkeypatch.setattr(pre_deploy_qa.subprocess, "run", fake_run)
    monkeypatch.setattr(pre_deploy_qa, "check_documentation_freshness", lambda: [])

    result = pre_deploy_qa.main()

    assert result == 8
    assert commands == [[pre_deploy_qa.sys.executable, "scripts/skill_contract_qa.py"]]


def test_pre_deploy_qa_stops_when_orchestrator_gate_fails(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return_code = 6 if command[1] == "scripts/orchestrator_gate.py" else 0
        return type("Completed", (), {"returncode": return_code})()

    monkeypatch.setattr(pre_deploy_qa.subprocess, "run", fake_run)
    monkeypatch.setattr(pre_deploy_qa, "check_documentation_freshness", lambda: [])

    result = pre_deploy_qa.main()

    assert result == 6
    assert commands == [
        [pre_deploy_qa.sys.executable, "scripts/skill_contract_qa.py"],
        [pre_deploy_qa.sys.executable, "scripts/orchestrator_gate.py"],
    ]


def test_pre_deploy_qa_stops_when_intake_flow_rehearsal_fails(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return_code = 5 if command[1] == "scripts/intake_flow_rehearsal.py" else 0
        return type("Completed", (), {"returncode": return_code})()

    monkeypatch.setattr(pre_deploy_qa.subprocess, "run", fake_run)
    monkeypatch.setattr(pre_deploy_qa, "check_documentation_freshness", lambda: [])

    result = pre_deploy_qa.main()

    assert result == 5
    assert commands == [
        [pre_deploy_qa.sys.executable, "scripts/skill_contract_qa.py"],
        [pre_deploy_qa.sys.executable, "scripts/orchestrator_gate.py"],
        [pre_deploy_qa.sys.executable, "scripts/intake_flow_rehearsal.py"],
    ]


def test_orchestrator_gate_runs_product_readiness_and_targeted_regressions(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return type("Completed", (), {"returncode": 0})()

    monkeypatch.setattr(orchestrator_gate.subprocess, "run", fake_run)

    result = orchestrator_gate.main()

    assert result == 0
    assert commands[0] == [
        orchestrator_gate.sys.executable,
        "scripts/product_orchestrator.py",
        "--all",
    ]
    assert commands[1][:3] == [
        orchestrator_gate.sys.executable,
        "-m",
        "pytest",
    ]
    basetemp_args = [item for item in commands[1] if item.startswith("--basetemp=")]
    assert len(basetemp_args) == 1
    assert basetemp_args[0].startswith(f"--basetemp={orchestrator_gate.TARGETED_BASETEMP}-")
    assert "tests/test_llm_mapping.py::test_extract_params_accepts_standalone_known_delivery_city" in commands[1]
    assert "tests/test_llm_mapping.py::test_extract_params_accepts_live_sergiev_posad_reply" in commands[1]
    assert "tests/test_intake_logic.py::test_completed_caption_stays_business_focused" in commands[1]
    assert "tests/test_intake_logic.py::test_ac_box_illustration_is_sent_only_on_initial_missing_prompt" in commands[1]
    assert "tests/test_intake_logic.py::test_ac_boxes_confirmation_sends_size_illustration" in commands[1]
    assert (
        "tests/test_intake_logic.py::"
        "test_ac_boxes_missing_defaults_variant_to_extension_and_notifies_manager"
    ) in commands[1]
    assert "tests/test_intake_logic.py::test_ac_boxes_default_variant_notice_is_sent_with_html" in commands[1]
    assert (
        "tests/test_intake_logic.py::"
        "test_ac_boxes_missing_prompt_without_extension_button_accepts_variant"
    ) in commands[1]
    assert (
        "tests/test_intake_logic.py::"
        "test_ac_boxes_initial_missing_prompt_shows_without_extension_button"
    ) in commands[1]
    assert (
        "tests/test_intake_logic.py::"
        "test_ac_boxes_ordered_dimensions_answer_fills_width_height_depth"
    ) in commands[1]
    assert (
        "tests/test_intake_logic.py::"
        "test_answer_missing_param_does_not_treat_company_as_city"
    ) in commands[1]
    assert "tests/test_intake_logic.py::test_retry_button_restores_latest_draft_after_restart" in commands[1]
    assert (
        "tests/test_intake_logic.py::"
        "test_cancelall_then_new_ready_intake_does_not_offer_cancelled_draft"
    ) in commands[1]


def test_orchestrator_gate_best_effort_cleans_old_per_pid_basetemps(tmp_path, monkeypatch):
    artifacts = tmp_path / "tests_artifacts"
    old_dir = artifacts / "orchestrator-gate-111"
    fresh_dir = artifacts / "orchestrator-gate-222"
    fixed_dir = artifacts / "orchestrator-gate"
    old_dir.mkdir(parents=True)
    fresh_dir.mkdir()
    fixed_dir.mkdir()
    old_time = time.time() - 48 * 60 * 60
    monkeypatch.setattr(orchestrator_gate, "ROOT", tmp_path)
    monkeypatch.setattr(orchestrator_gate.time, "time", lambda: old_time + 48 * 60 * 60)
    orchestrator_gate.os.utime(old_dir, (old_time, old_time))

    orchestrator_gate.cleanup_targeted_basetemps(max_age_seconds=24 * 60 * 60)

    assert not old_dir.exists()
    assert fresh_dir.exists()
    assert fixed_dir.exists()


def test_auto_orchestrator_skips_unrelated_changes(monkeypatch, capsys):
    monkeypatch.setattr(
        auto_orchestrator,
        "run_orchestrator_gate",
        lambda: (_ for _ in ()).throw(AssertionError("gate should not run")),
    )

    result = auto_orchestrator.main(["--changed-file", "docs/request-flow.md"])

    assert result == 0
    assert "skipped" in capsys.readouterr().out


def test_auto_orchestrator_runs_for_product_orchestrator_changes(monkeypatch):
    calls = []
    monkeypatch.setattr(auto_orchestrator, "run_orchestrator_gate", lambda: calls.append("gate") or 0)

    result = auto_orchestrator.main(["--changed-file", "bot/products/orchestrator.py"])

    assert result == 0
    assert calls == ["gate"]


def test_auto_orchestrator_force_runs_without_watched_changes(monkeypatch):
    calls = []
    monkeypatch.setattr(auto_orchestrator, "collect_changed_files", lambda: ("docs/request-flow.md",))
    monkeypatch.setattr(auto_orchestrator, "run_orchestrator_gate", lambda: calls.append("gate") or 0)

    result = auto_orchestrator.main(["--force"])

    assert result == 0
    assert calls == ["gate"]


def test_auto_orchestrator_returns_gate_failure(monkeypatch):
    monkeypatch.setattr(auto_orchestrator, "run_orchestrator_gate", lambda: 7)

    result = auto_orchestrator.main(["--changed-file", "scripts/product_orchestrator.py"])

    assert result == 7


def test_install_auto_orchestrator_hook_writes_executable_hook(tmp_path):
    hook_path = tmp_path / "hooks" / "pre-commit"

    install_auto_orchestrator_hook.install_hook(hook_path)

    hook = hook_path.read_text(encoding="utf-8")
    assert install_auto_orchestrator_hook.HOOK_MARKER in hook
    assert "python scripts/auto_orchestrator.py --list" in hook
    assert "python scripts/auto_junior.py --base staged --list || true" in hook
    if os.name != "nt":
        assert hook_path.stat().st_mode & stat.S_IXUSR


def test_install_auto_orchestrator_hook_refuses_existing_custom_hook(tmp_path):
    hook_path = tmp_path / "hooks" / "pre-commit"
    hook_path.parent.mkdir()
    hook_path.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
    before = hook_path.read_text(encoding="utf-8")

    try:
        install_auto_orchestrator_hook.install_hook(hook_path)
    except SystemExit as exc:
        assert "Refusing to overwrite" in str(exc)
    else:
        raise AssertionError("expected SystemExit")

    assert hook_path.read_text(encoding="utf-8") == before


def test_install_auto_orchestrator_hook_force_overwrites_custom_hook(tmp_path):
    hook_path = tmp_path / "hooks" / "pre-commit"
    hook_path.parent.mkdir()
    hook_path.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")

    install_auto_orchestrator_hook.install_hook(hook_path, force=True)

    assert install_auto_orchestrator_hook.HOOK_MARKER in hook_path.read_text(encoding="utf-8")


def test_pre_deploy_qa_stops_when_documentation_is_stale(monkeypatch, capsys):
    monkeypatch.setattr(
        pre_deploy_qa,
        "check_documentation_freshness",
        lambda: ["docs/request-flow.md:1: Known follow-up: stale"],
    )
    monkeypatch.setattr(
        pre_deploy_qa.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("subprocess should not run")),
    )

    result = pre_deploy_qa.main()

    assert result == 9
    assert "Stale documentation markers found" in capsys.readouterr().err


def test_documentation_freshness_allows_resolved_historical_blockers(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    decisions = tmp_path / "work" / "completed" / "phase-1-mop"
    patterns = tmp_path / ".claude" / "skills" / "project-knowledge" / "references"
    docs.mkdir()
    decisions.mkdir(parents=True)
    patterns.mkdir(parents=True)
    (docs / "request-flow.md").write_text(
        "2026-05-12 follow-up: fixed and documented\n",
        encoding="utf-8",
    )
    (decisions / "decisions.md").write_text(
        "Status at the time: waiting for Ollama update\n"
        "Resolved by later entry: no longer blocked on Ollama\n",
        encoding="utf-8",
    )
    (patterns / "patterns.md").write_text(
        "Retry duplicate-prevention is covered by targeted regression tests.\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(pre_deploy_qa, "ROOT", tmp_path)

    assert pre_deploy_qa.check_documentation_freshness() == []


def test_documentation_freshness_checks_project_knowledge(tmp_path, monkeypatch):
    patterns = tmp_path / ".claude" / "skills" / "project-knowledge" / "references"
    patterns.mkdir(parents=True)
    (patterns / "patterns.md").write_text(
        "Retry duplicate-prevention still needs a targeted failure/retry test.\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(pre_deploy_qa, "ROOT", tmp_path)

    assert pre_deploy_qa.check_documentation_freshness() == [
        ".claude\\skills\\project-knowledge\\references\\patterns.md:1: "
        "Retry duplicate-prevention still needs a targeted failure/retry test."
    ]


def test_local_model_quality_checks_expected_fields():
    case = local_model_quality.LiveQualityCase(
        name="sample",
        text="text",
        expected_product="Короба кондиционеров",
        expected_params={"цвет": "7024"},
        expected_fields={"quantity": 2},
    )

    errors = local_model_quality._check_result(
        case,
        {
            "product_type": "Короба кондиционеров",
            "params": {"цвет": "7024"},
            "quantity": 2,
        },
    )

    assert errors == []


def test_local_model_quality_returns_failure_report_on_model_error(monkeypatch):
    def fail_call(text, product_type=None):
        raise RuntimeError("ollama unavailable")

    monkeypatch.setattr(local_model_quality.llm, "_call_ollama", fail_call)

    result = local_model_quality._run_case(local_model_quality.LIVE_CASES[0])

    assert result["passed"] is False
    assert result["errors"][0].startswith("model_call_failed: RuntimeError")


def test_local_model_quality_json_report(monkeypatch, capsys):
    monkeypatch.setattr(local_model_quality, "_installed_model_error", lambda model: None)
    monkeypatch.setattr(
        local_model_quality,
        "_run_case",
        lambda case: {"name": case.name, "passed": True, "errors": [], "result": {}},
    )

    result = local_model_quality.main(["qwen2.5:7b", "--limit", "1", "--json"])

    assert result == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["model"] == "qwen2.5:7b"
    assert payload["passed"] == 1
    assert payload["total"] == 1


def test_local_model_quality_stops_when_model_missing(monkeypatch, capsys):
    monkeypatch.setattr(
        local_model_quality,
        "_installed_model_error",
        lambda model: f"Ollama model is not installed: {model}",
    )

    result = local_model_quality.main(["missing-model"])

    assert result == 2
    assert "Ollama model is not installed: missing-model" in capsys.readouterr().out
