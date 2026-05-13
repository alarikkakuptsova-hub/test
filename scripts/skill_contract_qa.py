from __future__ import annotations

import argparse
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILLS_ROOT = ROOT / ".claude" / "skills"
INDEX_PATH = SKILLS_ROOT / "INDEX.md"

REQUIRED_INDEX_FIELDS = (
    "status",
    "path",
    "short_description",
    "when_to_use",
    "owns",
    "inputs",
    "outputs",
    "acceptance_summary",
    "failure_handling",
    "verification",
)
REQUIRED_SKILL_SECTIONS = (
    "## Short Description",
    "## When To Use",
    "## Inputs",
    "## Outputs",
    "## Workflow",
    "## Acceptance Criteria",
    "## Failure Handling",
    "## Verification Commands/Tests",
)
VALID_STATUSES = {"available", "planned"}


def _skill_cards(index_text: str) -> list[tuple[str, str]]:
    cards: list[tuple[str, str]] = []
    matches = list(re.finditer(r"^### ([^\r\n]+)", index_text, flags=re.MULTILINE))
    for position, match in enumerate(matches):
        start = match.end()
        end = matches[position + 1].start() if position + 1 < len(matches) else len(index_text)
        cards.append((match.group(1).strip(), index_text[start:end]))
    return cards


def _field_value(card_body: str, field_name: str) -> str | None:
    pattern = rf"^- `{re.escape(field_name)}`: ?(.+)$"
    match = re.search(pattern, card_body, flags=re.MULTILINE)
    if not match:
        return None
    return match.group(1).strip()


def check_skill_contracts(root: Path = ROOT) -> list[str]:
    findings: list[str] = []
    skills_root = root / ".claude" / "skills"
    index_path = skills_root / "INDEX.md"

    if not index_path.exists():
        return [f"missing skill index: {index_path.relative_to(root)}"]

    index_text = index_path.read_text(encoding="utf-8")
    cards = _skill_cards(index_text)
    if not cards:
        findings.append("skill index has no skill cards")

    indexed_paths: set[Path] = set()
    for skill_name, body in cards:
        for field_name in REQUIRED_INDEX_FIELDS:
            if _field_value(body, field_name) is None:
                findings.append(f"{skill_name}: missing index field `{field_name}`")

        status = _field_value(body, "status")
        if status is not None and status.strip("`") not in VALID_STATUSES:
            findings.append(f"{skill_name}: invalid status `{status}`")

        path_value = _field_value(body, "path")
        if path_value is None:
            continue
        relative_path = Path(path_value.strip("`"))
        indexed_paths.add(relative_path)
        absolute_path = root / relative_path
        if status == "`available`" and not absolute_path.exists():
            findings.append(f"{skill_name}: available skill file missing: {relative_path}")

    for skill_path in sorted(skills_root.glob("*/SKILL.md")):
        relative_path = skill_path.relative_to(root)
        if relative_path not in indexed_paths:
            findings.append(f"{relative_path}: skill is missing from INDEX.md")
            continue

        text = skill_path.read_text(encoding="utf-8")
        if not text.startswith("---"):
            findings.append(f"{relative_path}: missing front matter")
        for section in REQUIRED_SKILL_SECTIONS:
            if section not in text:
                findings.append(f"{relative_path}: missing section `{section}`")

    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate project skill contracts.")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)

    findings = check_skill_contracts(args.root)
    if findings:
        print("Skill contract QA failed:")
        for finding in findings:
            print(f"- {finding}")
        return 8

    print("Skill contract QA passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
