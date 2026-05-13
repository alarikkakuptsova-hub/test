from __future__ import annotations

from pathlib import Path

from scripts import skill_contract_qa


def _write_skill(root: Path, name: str, body: str | None = None) -> None:
    skill_dir = root / ".claude" / "skills" / name
    skill_dir.mkdir(parents=True)
    skill_dir.joinpath("SKILL.md").write_text(
        body
        or """---
name: sample
description: Sample skill.
---

# Sample

## Short Description

Sample.

## When To Use

- Sample trigger.

## Inputs

- Sample input.

## Outputs

- Sample output.

## Workflow

1. Sample workflow.

## Acceptance Criteria

- Sample criterion.

## Failure Handling

- Sample failure.

## Verification Commands/Tests

```powershell
pytest tests/test_sample.py
```
""",
        encoding="utf-8",
    )


def _write_index(root: Path, status: str = "available") -> None:
    skills = root / ".claude" / "skills"
    skills.mkdir(parents=True, exist_ok=True)
    skills.joinpath("INDEX.md").write_text(
        f"""# Skill Index

### sample

- `status`: `{status}`
- `path`: `.claude/skills/sample/SKILL.md`
- `short_description`: Sample.
- `when_to_use`: Sample trigger.
- `owns`: Sample ownership.
- `inputs`: Sample input.
- `outputs`: Sample output.
- `acceptance_summary`: Sample acceptance.
- `failure_handling`: Sample failure.
- `verification`: Sample verification.
""",
        encoding="utf-8",
    )


def test_skill_contract_qa_accepts_valid_index_and_skill(tmp_path):
    _write_index(tmp_path)
    _write_skill(tmp_path, "sample")

    assert skill_contract_qa.check_skill_contracts(tmp_path) == []


def test_skill_contract_qa_requires_available_skill_file(tmp_path):
    _write_index(tmp_path)

    assert skill_contract_qa.check_skill_contracts(tmp_path) == [
        "sample: available skill file missing: .claude\\skills\\sample\\SKILL.md"
    ]


def test_skill_contract_qa_allows_missing_planned_skill_file(tmp_path):
    _write_index(tmp_path, status="planned")

    assert skill_contract_qa.check_skill_contracts(tmp_path) == []


def test_skill_contract_qa_requires_sections(tmp_path):
    _write_index(tmp_path)
    _write_skill(
        tmp_path,
        "sample",
        """---
name: sample
description: Sample skill.
---

# Sample
""",
    )

    findings = skill_contract_qa.check_skill_contracts(tmp_path)

    assert ".claude\\skills\\sample\\SKILL.md: missing section `## Workflow`" in findings
