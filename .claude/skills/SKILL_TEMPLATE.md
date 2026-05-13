# Skill Template

Use this template for every project skill. The index card in
`.claude/skills/INDEX.md` is the discovery surface; this full body is the
operational contract opened only after the skill is selected.

````markdown
---
name: skill-name
description: One short sentence describing when Codex should use this skill.
---

# Skill Name

## Short Description

What this skill does in one or two sentences.

## When To Use

- Concrete task trigger.
- Concrete file/domain trigger.
- Concrete failure pattern trigger.

## Inputs

- Required input artifact or fact.
- Optional input artifact or fact.
- Source-of-truth file or system.

## Outputs

- Expected changed file, artifact, decision, or QA result.
- Expected status/report payload.

## Workflow

1. Read the minimal required context.
2. Perform the skill-specific work.
3. Verify acceptance criteria.
4. Record reusable patterns or blockers.

## Acceptance Criteria

- Required observable outcome.
- Required test or verification result.
- Required report evidence.

## Failure Handling

- Which failures require rework.
- Which failures are `blocked`.
- Which failures are `manual_required`.
- What must be reported to the user or orchestrator.

## Verification Commands/Tests

```powershell
# Replace with skill-specific commands.
pytest tests/path_to_relevant_tests.py
```

## Notes

- Reusable implementation notes.
- Known edge cases.
- Links to project references.
````

## Index Card Checklist

When adding a skill, also add or update its card in
`.claude/skills/INDEX.md` with:

- `name`
- `status`
- `path`
- `short_description`
- `when_to_use`
- `owns`
- `inputs`
- `outputs`
- `acceptance_summary`
- `failure_handling`
- `verification`
