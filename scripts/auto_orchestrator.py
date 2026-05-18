from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

WATCH_PATTERNS = (
    ".claude/agents/add-product/**",
    ".claude/skills/product-add-orchestrator/**",
    "bot/handlers/intake.py",
    "bot/products/**",
    "bot/services/llm.py",
    "bot/skill_sets.py",
    "scripts/add_product_scaffold.py",
    "scripts/orchestrator_gate.py",
    "scripts/product_orchestrator.py",
    "tests/test_add_product_scaffold.py",
    "tests/test_intake_logic.py",
    "tests/test_llm_mapping.py",
    "tests/test_product_orchestrator.py",
    "tests/test_quality_gates.py",
)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    changed_files = tuple(_normalize_path(path) for path in args.changed_file) or collect_changed_files()
    watched_files = tuple(path for path in changed_files if is_watched_path(path))

    if not watched_files and not args.force:
        print("Auto orchestrator: skipped (no watched orchestrator/product changes).")
        return 0

    if args.list:
        if watched_files:
            print("Auto orchestrator watched changes:")
            for path in watched_files:
                print(f"- {path}")
        elif args.force:
            print("Auto orchestrator forced run.")
        sys.stdout.flush()

    return run_orchestrator_gate()


def collect_changed_files() -> tuple[str, ...]:
    files: set[str] = set()
    for command in (
        ["git", "diff", "--name-only"],
        ["git", "diff", "--name-only", "--cached"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ):
        completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
        if completed.returncode != 0:
            continue
        files.update(_normalize_path(line) for line in completed.stdout.splitlines() if line.strip())
    return tuple(sorted(files))


def is_watched_path(path: str) -> bool:
    normalized = _normalize_path(path)
    return any(fnmatch.fnmatch(normalized, pattern) for pattern in WATCH_PATTERNS)


def run_orchestrator_gate() -> int:
    command = [sys.executable, "scripts/orchestrator_gate.py"]
    print("+ " + " ".join(command))
    completed = subprocess.run(command, cwd=ROOT)
    return int(completed.returncode)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run orchestrator_gate only when orchestrator/product files changed."
    )
    parser.add_argument(
        "--changed-file",
        action="append",
        default=[],
        help="Changed file to evaluate. Repeat for tests or hook integrations.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run orchestrator_gate even when no watched files changed.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Print watched files before running.",
    )
    return parser.parse_args(argv)


def _normalize_path(path: str) -> str:
    return path.strip().replace("\\", "/")


if __name__ == "__main__":
    raise SystemExit(main())
