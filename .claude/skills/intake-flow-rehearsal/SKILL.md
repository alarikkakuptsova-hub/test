---
name: intake-flow-rehearsal
description: Use before deploy to rehearse five deterministic intake QA scenarios against real handlers with mocked external services.
---

# Intake Flow Rehearsal

## Short Description

Separate QA assistant for intake orchestration. It verifies that real intake
handlers can complete, cancel, retry, and pass runtime artifact acceptance
before deploy. It is not runtime orchestrator logic and must not add
rehearsal-only hooks to production code.

## When To Use

- Running pre-deploy QA for intake behavior.
- Changing intake continuation, artifact acceptance, cancel, retry, or
  operation-log behavior.
- Moving pytest fakes into shared rehearsal harness helpers.
- Checking that mocked external services still exercise real dispatcher,
  handler, SQLite, PDF render, and acceptance logic.

## Inputs

- Real dispatcher from `bot.main:create_dispatcher()` or direct public intake
  entry points for focused scenario setup.
- In-memory SQLite database.
- Synthetic Telegram updates or deterministic FSM state.
- Temporary PDF/drawing paths.
- Mocked Telegram, Sheets, YouGile, Ollama, and Excel boundaries.
- Service recorder and operation-log rows.

## Outputs

- Human-readable PASS/FAIL row for each scenario.
- Non-zero process result if any scenario fails.
- Structural evidence from return dicts, SQLite, operation logs, service
  recorder calls, and disk artifacts.
- Clear blocker when PyMuPDF is unavailable.

## Workflow

1. Create an isolated temp workspace and fresh in-memory SQLite database.
2. Build real dispatcher/handler context and install mocked service boundaries.
3. Drive each scenario through real intake behavior until completion, cancel,
   retry, or acceptance failure.
4. Assert structural signals and artifact evidence.
5. Record PASS/FAIL for the scenario, clean up temp state, and continue with
   remaining scenarios.
6. Exit non-zero after all scenarios if any failed.

## Scenario Contract

1. `dry_run_no_drawing`: dry-run completes, creates no committed external
   Sheets/YouGile/Excel side effects, and does not complete as a real order.
2. `flow_no_drawing`: normal intake without drawing completes, produces a
   renderable PDF, and returns completed plus accepted acceptance result.
3. `flow_with_drawing`: normal intake with PNG drawing completes, PDF contains
   visible drawing evidence, and recorder shows drawing attachment behavior.
4. `cancel_during_processing`: injected processing-time cancel returns
   `cancelled_manual`, stores that status in SQLite, and prevents downstream
   committed side effects after cancel.
5. `retry_after_acceptance_gap`: first pass fails artifact acceptance, retry
   repairs the missing artifact, returns completed plus accepted, and does not
   duplicate idempotent external operations.

## Mock And Real Boundary

Real:

- `bot.main:create_dispatcher()` and aiogram handler routing.
- Public intake entry points and runtime artifact acceptance.
- In-memory SQLite schema and `operation_log`.
- Minimal valid PDFs and PDF rendering through PyMuPDF.

Mocked:

- Telegram transport/session.
- Google Sheets writes.
- YouGile card/upload calls.
- Ollama/extraction responses when deterministic scenario setup needs it.
- Excel COM/xlwings export; fake export must create plausible PDF and sidecar
  artifacts matching runtime expectations.

## Acceptance Criteria

- All five scenarios run every time; one failure must not stop later scenarios.
- Process exits non-zero if any scenario fails.
- Assertions use structural signals: return dicts, request/draft status,
  `operation_log`, service recorder calls, and disk artifacts.
- Missing PyMuPDF is a hard blocker/red result, never a skip.
- Rehearsal does not assert Russian Telegram UX copy.
- Rehearsal does not cover live Telegram API, real Excel COM/recalc/layout,
  real Sheets/YouGile APIs, real Ollama latency/quality, or LLM extraction
  quality. LLM extraction quality remains owned by `llm_quality`.

## Failure Handling

- Missing required artifact or failed required operation: scenario FAIL.
- Missing PyMuPDF: scenario FAIL with clear blocker.
- Unexpected external side effect in a mocked boundary: scenario FAIL.
- Production hook required only for rehearsal convenience: block and request a
  separate approved refactor.

## Verification Commands/Tests

```powershell
python scripts/intake_flow_rehearsal.py
python -m pytest tests/test_quality_gates.py
python -m pytest tests/test_intake_logic.py tests/test_e2e_intake_flow.py
python scripts/pre_deploy_qa.py
```

Run the standalone rehearsal first for scenario detail, then targeted pytest,
then full pre-deploy QA before release acceptance.
