from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


DEFAULT_DENY_PATTERNS = (
    ".env",
    ".env.*",
    "credentials/**",
    "**/*secret*",
    "**/*token*",
    "**/*.key",
    "**/*.pem",
)


@dataclass(frozen=True)
class PatchSafetyResult:
    ok: bool
    changed_files: list[str]
    errors: list[str]


def check_patch_safety(
    patch: str,
    allow_patterns: list[str],
    deny_patterns: list[str] | None = None,
) -> PatchSafetyResult:
    deny = list(DEFAULT_DENY_PATTERNS)
    if deny_patterns:
        deny.extend(deny_patterns)

    changed_files = sorted(_extract_changed_files(patch))
    errors: list[str] = []
    if not changed_files:
        errors.append("patch does not contain changed files")

    normalized_allow = [_normalize_pattern(pattern) for pattern in allow_patterns]
    normalized_deny = [_normalize_pattern(pattern) for pattern in deny]

    for path in changed_files:
        if _is_unsafe_path(path):
            errors.append(f"unsafe path in patch: {path}")
            continue
        if any(fnmatch.fnmatch(path, pattern) for pattern in normalized_deny):
            errors.append(f"denied path changed: {path}")
        if normalized_allow and not any(fnmatch.fnmatch(path, pattern) for pattern in normalized_allow):
            errors.append(f"path is outside allow-list: {path}")

    return PatchSafetyResult(ok=not errors, changed_files=changed_files, errors=errors)


def _extract_changed_files(patch: str) -> set[str]:
    files: set[str] = set()
    for line in patch.splitlines():
        if line.startswith("+++ ") or line.startswith("--- "):
            candidate = line[4:].strip()
            if candidate == "/dev/null":
                continue
            files.add(_normalize_diff_path(candidate))
        elif line.startswith("diff --git "):
            match = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            if match:
                files.add(_normalize_diff_path(match.group(2)))
    return {path for path in files if path}


def _normalize_diff_path(path: str) -> str:
    normalized = path.strip().replace("\\", "/")
    if normalized.startswith("a/") or normalized.startswith("b/"):
        normalized = normalized[2:]
    return normalized


def _normalize_pattern(pattern: str) -> str:
    return pattern.strip().replace("\\", "/")


def _is_unsafe_path(path: str) -> bool:
    pure = PurePosixPath(path)
    if pure.is_absolute():
        return True
    if ".." in pure.parts:
        return True
    if Path(path).drive:
        return True
    return False
