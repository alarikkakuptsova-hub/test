from __future__ import annotations

import argparse
import fnmatch
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal


ROOT = Path(__file__).resolve().parents[1]
ASSIGNMENTS_PATH = ROOT / "scripts" / "junior" / "assignments.json"
JUNIOR_NOTES_PREFIX = "work/junior-notes/"
BaseMode = Literal["staged", "worktree", "merge-base"]


class AssignmentError(ValueError):
    pass


@dataclass(frozen=True)
class JuniorAssignment:
    id: str
    trigger_paths: tuple[str, ...]
    task: str
    allow: tuple[str, ...]
    context: tuple[str, ...]
    tests: tuple[str, ...]


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        assignments = load_assignments(ASSIGNMENTS_PATH)
    except AssignmentError as exc:
        print(f"Auto junior assignment error: {exc}", file=sys.stderr)
        return 2

    changed_files = collect_changed_files(args.base, target=args.target)
    if args.only and not any(assignment.id == args.only for assignment in assignments):
        print(f"Auto junior assignment not found: {args.only}", file=sys.stderr)
        return 2
    matched = tuple(match_assignments(assignments, changed_files, only=args.only))

    if args.list:
        print_matches(matched, args.base, changed_files)

    if not args.run:
        return 0

    if not matched:
        print("Auto junior: skipped (no junior assignment matched).")
        return 0

    exit_code = 0
    for assignment in matched:
        result = run_junior_assignment(assignment)
        if result != 0 and exit_code == 0:
            exit_code = result
    return exit_code


def load_assignments(path: Path = ASSIGNMENTS_PATH) -> tuple[JuniorAssignment, ...]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise AssignmentError(f"registry not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise AssignmentError(f"registry is not valid JSON: {path}") from exc

    if not isinstance(raw, list):
        raise AssignmentError("registry must be a JSON array")

    assignments: list[JuniorAssignment] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise AssignmentError(f"assignment #{index} must be an object")
        if "mode" in item:
            raise AssignmentError(f"assignment {item.get('id', index)!r} must not define mode")

        assignment = JuniorAssignment(
            id=_required_string(item, "id", index),
            trigger_paths=_required_string_tuple(item, "trigger_paths", index),
            task=_required_string(item, "task", index),
            allow=_required_string_tuple(item, "allow", index),
            context=_optional_string_tuple(item, "context", index),
            tests=_optional_string_tuple(item, "tests", index, normalize=False),
        )
        if assignment.id in seen_ids:
            raise AssignmentError(f"duplicate assignment id: {assignment.id}")
        seen_ids.add(assignment.id)
        _validate_assignment(assignment)
        assignments.append(assignment)
    return tuple(assignments)


def collect_changed_files(base: BaseMode, *, target: str | None = None) -> tuple[str, ...]:
    if base == "staged":
        return _unique_paths(run_git_text(["git", "diff", "--name-only", "--cached"]))
    if base == "worktree":
        files: list[str] = []
        files.extend(_unique_paths(run_git_text(["git", "diff", "--name-only"])))
        files.extend(_unique_paths(run_git_text(["git", "diff", "--name-only", "--cached"])))
        files.extend(_unique_paths(run_git_text(["git", "ls-files", "--others", "--exclude-standard"])))
        return tuple(sorted(set(files)))
    if base == "merge-base":
        compare_target = target or "dev"
        merge_base = run_git_text(["git", "merge-base", "HEAD", compare_target]).strip()
        if not merge_base:
            return ()
        return _unique_paths(run_git_text(["git", "diff", "--name-only", f"{merge_base}...HEAD"]))
    raise ValueError(f"unknown base mode: {base}")


def run_git_text(command: list[str]) -> str:
    completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    if completed.returncode != 0:
        return ""
    return completed.stdout


def match_assignments(
    assignments: tuple[JuniorAssignment, ...],
    changed_files: tuple[str, ...],
    *,
    only: str | None = None,
) -> tuple[JuniorAssignment, ...]:
    matched: list[JuniorAssignment] = []
    normalized_changes = tuple(_normalize_path(path) for path in changed_files)
    for assignment in assignments:
        if only and assignment.id != only:
            continue
        if any(_matches_any(path, assignment.trigger_paths) for path in normalized_changes):
            matched.append(assignment)
    return tuple(matched)


def print_matches(
    assignments: tuple[JuniorAssignment, ...],
    base: BaseMode,
    changed_files: tuple[str, ...],
) -> None:
    if not assignments:
        print("Auto junior: skipped (no junior assignment matched).")
        return

    print("Auto junior matched assignments:")
    for assignment in assignments:
        print(f"- {assignment.id}")
        print(f"  Run: python scripts/auto_junior.py --base {base} --run --only {assignment.id}")
    if changed_files:
        print("Changed files considered:")
        for path in changed_files:
            print(f"- {_normalize_path(path)}")


def run_junior_assignment(assignment: JuniorAssignment) -> int:
    task_path = write_task_file(assignment)
    command = [
        sys.executable,
        "scripts/delegate_junior.py",
        _relative(task_path),
        "--provider",
        "ollama",
        "--mode",
        "suggest",
    ]
    for pattern in assignment.allow:
        command.extend(["--allow", pattern])
    for path in assignment.context:
        command.extend(["--context", path])
    for test in assignment.tests:
        command.extend(["--test", test])

    print("+ " + " ".join(command))
    completed = subprocess.run(command, cwd=ROOT)
    return int(completed.returncode)


def write_task_file(assignment: JuniorAssignment) -> Path:
    run_root = ROOT / "work" / "junior-runs"
    run_root.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    task_path = run_root / f"auto-junior-{assignment.id}-{timestamp}.md"
    lines = [
        f"# Auto Junior Assignment: {assignment.id}",
        "",
        assignment.task.strip(),
        "",
        "Output constraints:",
        "- Create or update only the allowed junior note path.",
        "- Keep the note concise and senior-facing.",
        "- Do not propose implementation patches for product/orchestrator core files.",
        "- Focus on risks, review questions, edge cases, and verification commands.",
    ]
    task_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return task_path


def _validate_assignment(assignment: JuniorAssignment) -> None:
    if not assignment.trigger_paths:
        raise AssignmentError(f"assignment {assignment.id} has no trigger_paths")
    if not assignment.allow:
        raise AssignmentError(f"assignment {assignment.id} has no allow scope")
    for pattern in assignment.allow:
        normalized = _normalize_path(pattern)
        if not normalized.startswith(JUNIOR_NOTES_PREFIX):
            raise AssignmentError(
                f"assignment {assignment.id} allow scope is outside work/junior-notes: {pattern}"
            )
        if ".." in Path(normalized).parts:
            raise AssignmentError(f"assignment {assignment.id} has unsafe allow scope: {pattern}")


def _required_string(item: dict[str, Any], key: str, index: int) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AssignmentError(f"assignment #{index} missing string field: {key}")
    return value.strip()


def _required_string_tuple(
    item: dict[str, Any],
    key: str,
    index: int,
    *,
    normalize: bool = True,
) -> tuple[str, ...]:
    values = _optional_string_tuple(item, key, index, normalize=normalize)
    if not values:
        raise AssignmentError(f"assignment #{index} missing list field: {key}")
    return values


def _optional_string_tuple(
    item: dict[str, Any],
    key: str,
    index: int,
    *,
    normalize: bool = True,
) -> tuple[str, ...]:
    value = item.get(key, [])
    if not isinstance(value, list) or not all(isinstance(entry, str) and entry.strip() for entry in value):
        raise AssignmentError(f"assignment #{index} field must be a string list: {key}")
    if normalize:
        return tuple(_normalize_path(entry) for entry in value)
    return tuple(entry.strip() for entry in value)


def _matches_any(path: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(path, pattern) for pattern in patterns)


def _unique_paths(output: str) -> tuple[str, ...]:
    return tuple(sorted({_normalize_path(line) for line in output.splitlines() if line.strip()}))


def _normalize_path(path: str) -> str:
    return path.strip().replace("\\", "/")


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Detect and run local junior reviewer assignments."
    )
    parser.add_argument(
        "--base",
        choices=("staged", "worktree", "merge-base"),
        default="worktree",
        help="Changed-file base to inspect.",
    )
    parser.add_argument(
        "--target",
        default="dev",
        help="Target branch/ref for --base merge-base.",
    )
    parser.add_argument("--list", action="store_true", help="Print matching junior assignments.")
    parser.add_argument("--run", action="store_true", help="Run matching assignments in suggest mode.")
    parser.add_argument("--only", help="Limit detection/run to one assignment id.")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
