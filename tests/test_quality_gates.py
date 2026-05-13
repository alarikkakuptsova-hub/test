from __future__ import annotations

import json

from scripts import local_model_quality
from scripts import pre_deploy_qa


def test_pre_deploy_qa_runs_llm_quality_before_full_suite(monkeypatch):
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
        [pre_deploy_qa.sys.executable, "scripts/llm_quality.py"],
        [pre_deploy_qa.sys.executable, "-m", "pytest", "tests"],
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
