# Done Review: intake-flow-rehearsal

## Status

Done for the first automated gate implementation.

`intake-flow-rehearsal` is now a separate QA assistant with:

- a skill contract;
- code research notes;
- shared rehearsal harness helpers;
- a standalone executor;
- pre-deploy QA integration;
- gate-order tests.

## What changed

- Added `.claude/skills/intake-flow-rehearsal/SKILL.md`.
- Registered the skill in `.claude/skills/INDEX.md`.
- Added `scripts/intake_flow_rehearsal.py`.
- Added `tests/_intake_harness/` helpers for service recording, fake bot state, PDF generation, fake Excel export, and scenarios.
- Added `tests/test_intake_flow_rehearsal.py` for runner report and exit-code behavior.
- Applied developer-2 review polish: documented the `<= 18.0` visual threshold,
  clarified `already_exists` vs retry `skipped` rows, kept dead Excel helper
  code removed, and documented PDF geometry coupling.
- Hardened `scripts/orchestrator_gate.py` to use a per-process pytest basetemp
  (`tests_artifacts/orchestrator-gate-<pid>`) so stale Windows locks on the old
  fixed directory do not make pre-deploy red before tests run.
- Added best-effort cleanup for old per-process `orchestrator-gate-*`
  directories; cleanup errors are ignored so Windows locks cannot fail the gate.
- Added `intake_flow_rehearsal` to `scripts/pre_deploy_qa.py` between `orchestrator_gate` and `llm_quality`.
- Updated `tests/test_quality_gates.py` to protect the new order and fail-fast behavior.
- Recorded implementation research in `work/intake-flow-rehearsal/code-research.md`.

## Automated scenarios

The assistant now runs:

1. `dry_run_no_drawing`
2. `flow_no_drawing`
3. `flow_with_drawing`
4. `cancel_during_processing`
5. `retry_after_acceptance_gap`

All 5 pass locally.

## Known limitation

The first implementation drives the stable public intake continuation path rather than raw Telegram `dp.feed_update()` objects. This still verifies runtime artifact acceptance, retry, cancel, idempotency, PDF rendering, and drawing visibility. A future hardening task can add Dispatcher-level Update rehearsal if transport deserialization becomes a priority.

Safe shared fakes were migrated into `tests/_intake_harness/`: `test_intake_logic.py` now reuses the shared dummy state/message/callback objects, and `test_e2e_intake_flow.py` now reuses the shared service recorder and fake Excel export. The local `_write_valid_pdf` helper remains in `test_intake_logic.py` because several tests intentionally patch fake `fitz` renderers; moving that helper to the hard-PyMuPDF rehearsal helper would change those tests' purpose.

## Verification

- `python scripts\intake_flow_rehearsal.py` -> 5/5 PASS
- `python -m pytest --basetemp=tests_artifacts\quality-gates tests\test_quality_gates.py` -> 14 passed
- `python -m pytest --basetemp=tests_artifacts\intake-target tests\test_intake_logic.py::test_retry_after_artifact_acceptance_gap_regenerates_pdf_only tests\test_intake_logic.py::test_continue_after_params_stops_when_cancelled_during_processing tests\test_e2e_intake_flow.py` -> 3 passed
- `python scripts\skill_contract_qa.py` -> passed
- `python C:\Users\user\.codex\skills\.system\skill-creator\scripts\quick_validate.py .claude\skills\intake-flow-rehearsal` -> Skill is valid
- `python scripts\pre_deploy_qa.py` -> passed; full suite included 325 passed
- `python -m pytest --basetemp=tests_artifacts\intake-logic tests\test_intake_logic.py` -> 92 passed
- `python -m pytest --basetemp=tests_artifacts\e2e-harness tests\test_e2e_intake_flow.py` -> 1 passed
- `python -m pytest --basetemp=tests_artifacts\rehearsal-runner tests\test_intake_flow_rehearsal.py` -> 3 passed
- `python -m pytest --basetemp=tests_artifacts\e2e-harness tests\test_e2e_intake_flow.py` -> 1 passed after developer-2 review polish
- `python scripts\orchestrator_gate.py` -> passed with per-process basetemp
- `python scripts\pre_deploy_qa.py` -> passed after basetemp hardening; full suite included 325 passed
