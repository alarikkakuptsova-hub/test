from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot.config import config  # noqa: E402
from scripts.junior.ollama_client import OllamaClient, OllamaSettings  # noqa: E402
from scripts.junior.patch_safety import check_patch_safety  # noqa: E402
from scripts.junior.response import JuniorClientError  # noqa: E402
from scripts.junior.task_packet import build_task_packet  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    mode = args.mode or config.JUNIOR_MODE
    provider = args.provider or config.JUNIOR_PROVIDER

    task_path = (ROOT / args.task).resolve()
    if not _is_inside_root(task_path):
        print(f"Task file must be inside repository: {task_path}", file=sys.stderr)
        return 2
    if not task_path.exists():
        print(f"Task file does not exist: {task_path}", file=sys.stderr)
        return 2

    allow_patterns = [item.replace("\\", "/") for item in args.allow]
    context_paths = _resolve_context_paths(args.context or args.allow)
    task_text = task_path.read_text(encoding="utf-8")
    packet = build_task_packet(
        task_text=task_text,
        allow_patterns=allow_patterns,
        context_paths=context_paths,
        tests=args.test,
    )

    run_dir = _create_run_dir()
    (run_dir / "prompt.md").write_text(packet.prompt, encoding="utf-8")
    metadata = {
        "mode": mode,
        "provider": provider,
        "task": _relative(task_path),
        "allow": allow_patterns,
        "context_files": packet.context_files,
        "tests": args.test,
    }
    (run_dir / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    if mode == "dry-run":
        _write_review(run_dir, "dry-run: prompt built, provider was not called\n")
        print(f"Junior dry-run created: {_relative(run_dir)}")
        return 0

    if provider != "ollama":
        _write_review(run_dir, f"unsupported provider: {provider}\n")
        print(f"Unsupported junior provider: {provider}", file=sys.stderr)
        return 2

    try:
        client = OllamaClient(
            OllamaSettings(
                base_url=config.OLLAMA_BASE_URL,
                model=config.OLLAMA_JUNIOR_MODEL,
                timeout_seconds=config.OLLAMA_TIMEOUT_SECONDS,
            )
        )
        junior_response = client.request_patch(packet.prompt)
    except (JuniorClientError, OSError, ValueError) as exc:
        _write_review(run_dir, f"provider error: {type(exc).__name__}: {exc}\n")
        print(f"Junior provider failed: {exc}", file=sys.stderr)
        return 3

    patch_text = junior_response.patch
    if not patch_text.endswith("\n"):
        patch_text += "\n"

    (run_dir / "response.json").write_text(
        json.dumps(junior_response.raw, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (run_dir / "patch.diff").write_text(patch_text, encoding="utf-8")

    safety = check_patch_safety(patch_text, allow_patterns)
    review_lines = [
        f"summary: {junior_response.summary}",
        f"changed_files: {', '.join(safety.changed_files) or 'none'}",
        f"safety_ok: {safety.ok}",
    ]
    review_lines.extend(f"error: {error}" for error in safety.errors)

    if not safety.ok:
        _write_review(run_dir, "\n".join(review_lines) + "\n")
        print(f"Junior patch rejected by safety gates: {_relative(run_dir)}", file=sys.stderr)
        return 4

    if mode == "suggest":
        review_lines.append("suggest: patch saved but not applied")
        _write_review(run_dir, "\n".join(review_lines) + "\n")
        print(f"Junior suggestion saved: {_relative(run_dir)}")
        return 0

    if mode != "auto":
        review_lines.append(f"unknown mode: {mode}")
        _write_review(run_dir, "\n".join(review_lines) + "\n")
        print(f"Unknown junior mode: {mode}", file=sys.stderr)
        return 2

    check = _git_apply(run_dir / "patch.diff", check_only=True)
    if check.returncode != 0:
        review_lines.append("git apply --check failed")
        review_lines.append(check.stderr.strip() or check.stdout.strip())
        _write_review(run_dir, "\n".join(review_lines) + "\n")
        print(f"Junior patch did not apply cleanly: {_relative(run_dir)}", file=sys.stderr)
        return 5

    applied = _git_apply(run_dir / "patch.diff", check_only=False)
    if applied.returncode != 0:
        review_lines.append("git apply failed")
        review_lines.append(applied.stderr.strip() or applied.stdout.strip())
        _write_review(run_dir, "\n".join(review_lines) + "\n")
        print(f"Junior patch failed during apply: {_relative(run_dir)}", file=sys.stderr)
        return 5

    review_lines.append("auto: patch applied")
    _write_review(run_dir, "\n".join(review_lines) + "\n")
    print(f"Junior patch applied: {_relative(run_dir)}")
    return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Delegate a small coding task to the junior LLM worker.")
    parser.add_argument("task", help="Path to a markdown/text task file inside the repository.")
    parser.add_argument("--allow", action="append", default=[], help="Allowed write glob. Repeat as needed.")
    parser.add_argument("--context", action="append", default=[], help="Context file to include. Defaults to allow paths that exist.")
    parser.add_argument("--test", action="append", default=[], help="Suggested verification command. Repeat as needed.")
    parser.add_argument("--mode", choices=("dry-run", "suggest", "auto"), help="Overrides JUNIOR_MODE.")
    parser.add_argument("--provider", choices=("off", "ollama"), help="Overrides JUNIOR_PROVIDER.")
    return parser.parse_args(argv)


def _resolve_context_paths(paths: list[str]) -> list[Path]:
    resolved: list[Path] = []
    for item in paths:
        if any(char in item for char in "*?[]"):
            continue
        path = (ROOT / item).resolve()
        if _is_inside_root(path):
            resolved.append(path)
    return resolved


def _create_run_dir() -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run_dir = ROOT / "work" / "junior-runs" / timestamp
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir


def _write_review(run_dir: Path, text: str) -> None:
    (run_dir / "review.md").write_text(text, encoding="utf-8")


def _git_apply(patch_path: Path, check_only: bool) -> subprocess.CompletedProcess[str]:
    command = ["git", "apply"]
    if check_only:
        command.append("--check")
    command.append(str(patch_path))
    return subprocess.run(command, cwd=ROOT, text=True, capture_output=True)


def _is_inside_root(path: Path) -> bool:
    try:
        path.relative_to(ROOT)
    except ValueError:
        return False
    return True


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


if __name__ == "__main__":
    raise SystemExit(main())
