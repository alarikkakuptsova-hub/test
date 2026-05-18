from __future__ import annotations

import argparse
import os
import stat
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HOOK_MARKER = "# auto-orchestrator pre-commit hook"
HOOK_BODY = f"""#!/bin/sh
{HOOK_MARKER}
set -e

python scripts/auto_orchestrator.py --list
python scripts/auto_junior.py --base staged --list || true
"""


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    hooks_dir = resolve_hooks_dir()
    hook_path = hooks_dir / "pre-commit"
    install_hook(hook_path, force=args.force)
    print(f"Installed auto-orchestrator pre-commit hook: {hook_path}")
    return 0


def resolve_hooks_dir() -> Path:
    configured = _git_config("core.hooksPath")
    if configured:
        hooks_dir = Path(configured)
        if not hooks_dir.is_absolute():
            hooks_dir = ROOT / hooks_dir
        return hooks_dir
    return ROOT / ".git" / "hooks"


def install_hook(hook_path: Path, force: bool = False) -> None:
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    if hook_path.exists():
        existing = hook_path.read_text(encoding="utf-8")
        if HOOK_MARKER in existing:
            hook_path.write_text(HOOK_BODY, encoding="utf-8", newline="\n")
            _make_executable(hook_path)
            return
        if not force:
            raise SystemExit(
                f"Refusing to overwrite existing pre-commit hook: {hook_path}. "
                "Re-run with --force after reviewing it."
            )

    hook_path.write_text(HOOK_BODY, encoding="utf-8", newline="\n")
    _make_executable(hook_path)


def _git_config(key: str) -> str:
    completed = subprocess.run(
        ["git", "config", "--get", key],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


def _make_executable(path: Path) -> None:
    current_mode = path.stat().st_mode
    path.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Install a pre-commit hook that runs scripts/auto_orchestrator.py."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing non-auto-orchestrator pre-commit hook.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
