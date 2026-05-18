from __future__ import annotations

import json
from pathlib import Path

from scripts import auto_junior


def test_assignment_registry_rejects_mode_field(tmp_path: Path) -> None:
    registry = tmp_path / "assignments.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "id": "unsafe-mode",
                    "trigger_paths": ["bot/products/**"],
                    "task": "Review changes.",
                    "allow": ["work/junior-notes/review.md"],
                    "context": [],
                    "tests": [],
                    "mode": "auto",
                }
            ]
        ),
        encoding="utf-8",
    )

    try:
        auto_junior.load_assignments(registry)
    except auto_junior.AssignmentError as exc:
        assert "must not define mode" in str(exc)
    else:
        raise AssertionError("expected AssignmentError")


def test_assignment_registry_requires_notes_allow_scope(tmp_path: Path) -> None:
    registry = tmp_path / "assignments.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "id": "code-draft",
                    "trigger_paths": ["bot/products/**"],
                    "task": "Draft implementation.",
                    "allow": ["bot/products/registry.py"],
                    "context": [],
                    "tests": [],
                }
            ]
        ),
        encoding="utf-8",
    )

    try:
        auto_junior.load_assignments(registry)
    except auto_junior.AssignmentError as exc:
        assert "outside work/junior-notes" in str(exc)
    else:
        raise AssertionError("expected AssignmentError")


def test_committed_assignment_registry_is_valid() -> None:
    assignments = auto_junior.load_assignments()

    assert {assignment.id for assignment in assignments} >= {
        "product-orchestrator-review",
        "intake-extraction-review",
    }


def test_base_modes_collect_expected_changed_files(monkeypatch) -> None:
    commands: list[list[str]] = []

    def fake_git(command: list[str]) -> str:
        commands.append(command)
        if command == ["git", "diff", "--name-only", "--cached"]:
            return "bot/products/orchestrator.py\n"
        if command == ["git", "diff", "--name-only"]:
            return "docs/request-flow.md\n"
        if command == ["git", "ls-files", "--others", "--exclude-standard"]:
            return "scripts/auto_junior.py\n"
        if command == ["git", "merge-base", "HEAD", "dev"]:
            return "abc123\n"
        if command == ["git", "diff", "--name-only", "abc123...HEAD"]:
            return "bot/services/llm.py\n"
        raise AssertionError(f"unexpected command: {command}")

    monkeypatch.setattr(auto_junior, "run_git_text", fake_git)

    assert auto_junior.collect_changed_files("staged") == ("bot/products/orchestrator.py",)
    assert auto_junior.collect_changed_files("worktree") == (
        "bot/products/orchestrator.py",
        "docs/request-flow.md",
        "scripts/auto_junior.py",
    )
    assert auto_junior.collect_changed_files("merge-base", target="dev") == ("bot/services/llm.py",)


def test_list_reports_matching_assignment_without_running(monkeypatch, tmp_path: Path, capsys) -> None:
    registry = tmp_path / "assignments.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "id": "product-orchestrator-review",
                    "trigger_paths": ["bot/products/orchestrator.py"],
                    "task": "Review product orchestrator changes.",
                    "allow": ["work/junior-notes/product-orchestrator-review.md"],
                    "context": [],
                    "tests": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(auto_junior, "ASSIGNMENTS_PATH", registry)
    monkeypatch.setattr(auto_junior, "collect_changed_files", lambda base, target=None: ("bot/products/orchestrator.py",))
    monkeypatch.setattr(
        auto_junior,
        "run_junior_assignment",
        lambda assignment: (_ for _ in ()).throw(AssertionError("junior should not run")),
    )

    result = auto_junior.main(["--base", "staged", "--list"])

    assert result == 0
    output = capsys.readouterr().out
    assert "product-orchestrator-review" in output
    assert "python scripts/auto_junior.py --base staged --run --only product-orchestrator-review" in output


def test_run_forces_suggest_mode_in_delegate_command(monkeypatch, tmp_path: Path) -> None:
    registry = tmp_path / "assignments.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "id": "llm-review",
                    "trigger_paths": ["bot/services/llm.py"],
                    "task": "Review extraction risks.",
                    "allow": ["work/junior-notes/llm-review.md"],
                    "context": ["bot/services/llm.py"],
                    "tests": ["python -m pytest tests/test_llm_mapping.py -q"],
                }
            ]
        ),
        encoding="utf-8",
    )
    commands: list[list[str]] = []
    monkeypatch.setattr(auto_junior, "ASSIGNMENTS_PATH", registry)
    monkeypatch.setattr(auto_junior, "ROOT", tmp_path)
    monkeypatch.setattr(auto_junior, "collect_changed_files", lambda base, target=None: ("bot/services/llm.py",))

    def fake_run(command, cwd=None):
        commands.append(list(command))
        return type("Completed", (), {"returncode": 0})()

    monkeypatch.setattr(auto_junior.subprocess, "run", fake_run)

    result = auto_junior.main(["--base", "worktree", "--run"])

    assert result == 0
    assert len(commands) == 1
    assert "--mode" in commands[0]
    assert commands[0][commands[0].index("--mode") + 1] == "suggest"
    assert "auto" not in commands[0]


def test_tests_commands_are_not_path_normalized(tmp_path: Path) -> None:
    registry = tmp_path / "assignments.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "id": "windows-test-command",
                    "trigger_paths": ["bot/services/llm.py"],
                    "task": "Review extraction risks.",
                    "allow": ["work/junior-notes/llm-review.md"],
                    "context": [],
                    "tests": ["python -m pytest tests\\test_llm_mapping.py -q"],
                }
            ]
        ),
        encoding="utf-8",
    )

    assignment = auto_junior.load_assignments(registry)[0]

    assert assignment.tests == ("python -m pytest tests\\test_llm_mapping.py -q",)


def test_only_unknown_assignment_returns_error(monkeypatch, tmp_path: Path, capsys) -> None:
    registry = tmp_path / "assignments.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "id": "known-review",
                    "trigger_paths": ["bot/services/llm.py"],
                    "task": "Review extraction risks.",
                    "allow": ["work/junior-notes/llm-review.md"],
                    "context": [],
                    "tests": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(auto_junior, "ASSIGNMENTS_PATH", registry)
    monkeypatch.setattr(auto_junior, "collect_changed_files", lambda base, target=None: ("bot/services/llm.py",))

    result = auto_junior.main(["--base", "worktree", "--list", "--only", "typo"])

    assert result == 2
    assert "Auto junior assignment not found: typo" in capsys.readouterr().err
