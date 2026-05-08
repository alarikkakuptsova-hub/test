from __future__ import annotations

from scripts import pre_deploy_qa


def test_pre_deploy_qa_runs_llm_quality_before_full_suite(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return type("Completed", (), {"returncode": 0})()

    monkeypatch.setattr(pre_deploy_qa.subprocess, "run", fake_run)

    result = pre_deploy_qa.main()

    assert result == 0
    assert commands == [
        [pre_deploy_qa.sys.executable, "scripts/llm_quality.py"],
        [pre_deploy_qa.sys.executable, "-m", "pytest", "tests"],
    ]


def test_pre_deploy_qa_stops_when_llm_quality_fails(monkeypatch):
    commands: list[list[str]] = []

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return type("Completed", (), {"returncode": 7})()

    monkeypatch.setattr(pre_deploy_qa.subprocess, "run", fake_run)

    result = pre_deploy_qa.main()

    assert result == 7
    assert commands == [[pre_deploy_qa.sys.executable, "scripts/llm_quality.py"]]
