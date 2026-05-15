from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DOC_FRESHNESS_FILES = (
    Path("docs/request-flow.md"),
    Path("work/completed/phase-1-mop/decisions.md"),
    Path(".claude/skills/project-knowledge/references/patterns.md"),
)
STALE_DOC_MARKERS = (
    "Known follow-up:",
    "still needs",
    "needs final",
    "blocked on Ollama",
    "Session froze",
)
RESOLVED_DOC_MARKERS = (
    "resolved",
    "no longer blocked",
    "at the time",
    "status at the time",
    "phase status at this point in history",
)


def check_documentation_freshness() -> list[str]:
    findings: list[str] = []
    for relative_path in DOC_FRESHNESS_FILES:
        path = ROOT / relative_path
        if not path.exists():
            continue
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            normalized = line.casefold()
            if not any(marker.casefold() in normalized for marker in STALE_DOC_MARKERS):
                continue
            if any(marker in normalized for marker in RESOLVED_DOC_MARKERS):
                continue
            findings.append(f"{relative_path}:{line_number}: {line.strip()}")
    return findings


def main() -> int:
    stale_docs = check_documentation_freshness()
    if stale_docs:
        print("Stale documentation markers found:", file=sys.stderr)
        for finding in stale_docs:
            print(f"- {finding}", file=sys.stderr)
        return 9

    gates = (
        [sys.executable, "scripts/skill_contract_qa.py"],
        [sys.executable, "scripts/orchestrator_gate.py"],
        [sys.executable, "scripts/intake_flow_rehearsal.py"],
        [sys.executable, "scripts/llm_quality.py"],
        [sys.executable, "-m", "pytest", "--basetemp=tests_artifacts/pre-deploy", "tests"],
    )
    for command in gates:
        completed = subprocess.run(command, cwd=ROOT)
        if completed.returncode != 0:
            return int(completed.returncode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
