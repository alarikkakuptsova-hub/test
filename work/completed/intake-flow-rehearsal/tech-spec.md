---
created: 2026-05-15
status: draft
branch: dev
size: M
---

# Tech Spec: intake-flow-rehearsal

## Solution

Build `intake-flow-rehearsal` as a separate QA assistant for the orchestrator.

The assistant has two parts:

- a skill contract: `.claude/skills/intake-flow-rehearsal/SKILL.md`;
- a deterministic executor: `scripts/intake_flow_rehearsal.py`.

It runs during pre-deploy QA and rehearses 5 intake scenarios in-process. It does not own production intake behavior and does not become part of the runtime orchestrator.

## Architecture

### Components

- **`intake-flow-rehearsal` skill** — declares scenario contract, pass/fail criteria, scope, mock/real boundary, and known non-coverage.
- **`scripts/intake_flow_rehearsal.py`** — executes the assistant contract and returns process-level PASS/FAIL.
- **`tests/_intake_harness/`** — shared fake/test infrastructure used by both rehearsal and pytest tests.
- **`scripts/pre_deploy_qa.py`** — invokes the rehearsal as a separate gate after `orchestrator_gate`.
- **`tests/test_quality_gates.py`** — protects gate ordering and fail-fast behavior.

### Gate order

```text
docs_freshness
skill_contracts
orchestrator_gate
intake_flow_rehearsal
llm_quality
pytest
```

The rehearsal runs before `llm_quality` so failures in intake orchestration stop the pipeline before the slower LLM gate.

### Runtime boundary

The assistant may import and drive production code, but production code must not know about the assistant.

Allowed:

- call `create_dispatcher()`;
- call public handler/flow entry points through real Dispatcher updates;
- monkeypatch service modules in test/rehearsal scope;
- inspect SQLite and operation logs;
- create temporary PDF/drawing artifacts.

Not allowed without a separate approved refactor:

- adding rehearsal-only hooks to production code;
- changing orchestrator behavior only to make rehearsal easier;
- coupling assertions to Telegram message copy.

## Data Flow

For each scenario:

1. Create isolated temp workspace.
2. Create fresh in-memory SQLite DB.
3. Build real aiogram Dispatcher via `create_dispatcher()`.
4. Install fake Telegram session recorder.
5. Install fake services and `ServiceRecorder`.
6. Drive the scenario through public intake entry points (`start_intake_flow()`
   and/or `continue_after_params()`), using deterministic FSM state where this
   keeps the rehearsal stable.
7. Let real intake logic reach runtime artifact acceptance.
8. Run real artifact acceptance.
9. Assert structural signals:
   - public return value;
   - request status in SQLite;
   - operation_log;
   - service recorder calls;
   - disk artifacts.
10. Print one PASS/FAIL row.
11. Cleanup temp files.

The executor runs all 5 scenarios even if one fails, then exits non-zero if any failed.

## Files

### New files

```text
.claude/skills/intake-flow-rehearsal/SKILL.md
scripts/intake_flow_rehearsal.py
tests/_intake_harness/__init__.py
tests/_intake_harness/bot_session.py
tests/_intake_harness/services.py
tests/_intake_harness/excel.py
tests/_intake_harness/pdf.py
tests/_intake_harness/scenarios.py
```

### Modified files

```text
.claude/skills/INDEX.md
scripts/pre_deploy_qa.py
tests/test_quality_gates.py
tests/test_intake_logic.py
tests/test_e2e_intake_flow.py
```

Production code changes should be avoided unless code-research proves an existing public construction point is missing. Current expectation: `bot/main.py:create_dispatcher()` already exists and should be reused, not replaced.

## Harness Design

### `bot_session.py`

Provides fake Telegram transport.

Responsibilities:

- intercept bot session requests;
- record Telegram method names and payloads;
- avoid real network calls.

The recorder is only for Telegram outbound calls.

### `services.py`

Provides `ServiceRecorder` and fake service functions.

Responsibilities:

- record Sheets calls;
- record YouGile calls;
- record Ollama/extraction calls if needed;
- distinguish attempted calls from committed external side effects.

This must stay separate from Telegram recorder.

### `excel.py`

Provides fake Excel export.

Responsibilities:

- avoid real Excel COM/xlwings;
- create expected PDF path;
- create expected artifact sidecar if current acceptance requires it;
- support retry scenario by regenerating PDF.

### `pdf.py`

Provides real minimal PDF generation through PyMuPDF.

Responsibilities:

- create valid PDF without drawing;
- create valid PDF with embedded drawing PNG;
- reuse current visual threshold if production acceptance already defines one.

PyMuPDF absence is a hard failure.

### `scenarios.py`

Provides high-level scenario helpers.

Responsibilities:

- build updates;
- drive intake steps;
- keep scenario bodies readable;
- provide deterministic data compatible with current DB schema.

Request IDs should be deterministic by using fresh in-memory DBs. If DB uses integer autoincrement, do not force string IDs like `fake-1`.

## Scenarios

### 1. `dry_run_no_drawing`

Expected:

- dry-run completes;
- no committed Sheets/YouGile side effects;
- request is not completed as a real production order.

### 2. `flow_no_drawing`

Expected:

- public result indicates completed flow;
- acceptance result is accepted;
- PDF exists;
- PyMuPDF can render PDF;
- no drawing artifact is required.

### 3. `flow_with_drawing`

Expected:

- public result indicates completed flow;
- acceptance result is accepted;
- generated PDF contains visible drawing;
- visual smoke-check passes;
- drawing attachment behavior is represented in service recorder.

This scenario checks acceptance logic, not real Excel image insertion.

### 4. `cancel_during_processing`

Expected:

- public result indicates `cancelled_manual`;
- SQLite request status is `cancelled_manual`;
- attempted call at cancellation injection point may be recorded;
- no committed downstream operation after cancel;
- no YouGile card/PDF/drawing side effects after cancel.

If code-research finds a centralized operation wrapper, future hook can live there. If not, use service fake injection and do not add test-only production hooks.

### 5. `retry_after_acceptance_gap`

Expected:

- first pass intentionally creates artifact acceptance failure;
- exact first-pass result shape follows code-research findings;
- retry repairs missing artifact;
- second pass returns completed + accepted;
- idempotent external operations are not duplicated.

Assertions should use the mechanism actually present in code: operation_log, service recorder call counts, or both, depending on code-research.

## Decisions

### Decision 1: Separate assistant, not orchestrator extension

**Decision:** `intake-flow-rehearsal` is a separate QA assistant.

**Rationale:** Orchestrator processes real orders. Rehearsal verifies the orchestrator before deploy. Mixing both responsibilities would make runtime code wider and harder to reason about.

**Alternatives considered:** Put scenarios inside `orchestrator_gate.py` or `_accept_order_artifacts()`. Rejected because it would overload product readiness with E2E rehearsal and blur runtime/test boundaries.

### Decision 2: Python executor, not LLM agent

**Decision:** The assistant is deterministic Python code plus skill contract.

**Rationale:** Pre-deploy gates need speed, repeatability, and exact exit codes. LLM behavior is not appropriate for this layer.

### Decision 3: Shared test harness

**Decision:** Put reusable fakes in `tests/_intake_harness/`.

**Rationale:** Rehearsal and pytest tests must not drift into different fake worlds.

### Decision 4: Structural assertions only

**Decision:** Assertions use return values, DB state, operation logs, service recorder, and artifacts.

**Rationale:** Russian Telegram message text and UX copy change often and should not break QA gates.

## Dependencies

### New packages

None expected.

### Existing dependencies

- `aiogram` — real Dispatcher and Update models.
- `PyMuPDF` / `fitz` — real PDF render and drawing smoke-check.
- `pytest` test fakes and monkeypatch patterns — reused through harness design.

## Testing Strategy

### Unit tests

- harness helpers create valid fake services;
- PDF helper creates renderable PDFs;
- service recorder distinguishes attempted vs committed operations.

### Integration tests

- `scripts/intake_flow_rehearsal.py` can run standalone and report 5 scenario rows;
- `pre_deploy_qa.py` invokes the rehearsal in the correct order;
- existing intake retry/cancel tests migrate to harness without losing coverage.

### E2E tests

No real Telegram/Sheets/YouGile E2E inside this feature. Real external smoke remains release-level verification, not per-commit QA.

## Agent Verification Plan

Run:

```powershell
python scripts/intake_flow_rehearsal.py
python -m pytest tests/test_quality_gates.py
python -m pytest tests/test_intake_logic.py tests/test_e2e_intake_flow.py
python scripts/pre_deploy_qa.py
```

Expected:

- standalone rehearsal: 5/5 PASS;
- quality gate tests pass;
- existing intake tests pass;
- pre-deploy stops at rehearsal if rehearsal is red.

## Risks

| Risk | Mitigation |
|------|------------|
| Harness drifts from pytest fakes | Share fakes in `tests/_intake_harness/` |
| Rehearsal couples to message copy | Assert structural signals only |
| Production code gains test-only hooks | Require separate explicit refactor decision |
| PyMuPDF unavailable | Treat as blocker, not skip |
| Rehearsal mistaken for full live test | Document non-coverage in skill |

## User-Spec Deviations

None.

## Acceptance Criteria

- [ ] `intake-flow-rehearsal` is documented as a separate QA assistant.
- [ ] Runtime orchestrator remains responsible only for real intake order processing.
- [ ] New skill contract exists and describes 5 scenarios.
- [ ] New executor script exists and runs all scenarios.
- [ ] All external services are mocked.
- [ ] PyMuPDF PDF rendering is real and hard-fails if unavailable.
- [ ] Gate is inserted between `orchestrator_gate` and `llm_quality`.
- [ ] Gate order is protected by tests.
- [ ] Rehearsal output is deterministic and human-readable.
- [ ] Runtime assertions do not depend on Russian UX copy.

## Implementation Tasks

### Wave 1: Research closure and contract

#### Task 1: Finish code research
- **Description:** Complete `work/intake-flow-rehearsal/code-research.md` with the 10 researched questions and file/line citations.
- **Files to modify:** `work/intake-flow-rehearsal/code-research.md`
- **Files to read:** `bot/handlers/intake.py`, `bot/db.py`, `bot/main.py`, `tests/test_intake_logic.py`, `tests/test_e2e_intake_flow.py`

#### Task 2: Create assistant skill contract
- **Description:** Add `.claude/skills/intake-flow-rehearsal/SKILL.md` and register it in `.claude/skills/INDEX.md`.
- **Files to modify:** `.claude/skills/intake-flow-rehearsal/SKILL.md`, `.claude/skills/INDEX.md`

### Wave 2: Harness

#### Task 3: Create shared intake harness
- **Description:** Add `tests/_intake_harness/` with fake Telegram session, service recorder, fake services, fake Excel export, PDF helpers, and scenario helpers.
- **Files to modify:** `tests/_intake_harness/*`

#### Task 4: Migrate existing tests to harness
- **Description:** Reuse harness in current retry/cancel and dispatcher-level tests without changing intended coverage.
- **Files to modify:** `tests/test_intake_logic.py`, `tests/test_e2e_intake_flow.py`

### Wave 3: Assistant executor and gate

#### Task 5: Implement rehearsal executor
- **Description:** Add `scripts/intake_flow_rehearsal.py`, run all 5 scenarios, print PASS/FAIL table, exit non-zero on any failure.
- **Files to modify:** `scripts/intake_flow_rehearsal.py`
- **Verify-smoke:** `python scripts/intake_flow_rehearsal.py`

#### Task 6: Wire pre-deploy gate
- **Description:** Add `intake_flow_rehearsal` to `scripts/pre_deploy_qa.py` between `orchestrator_gate` and `llm_quality`.
- **Files to modify:** `scripts/pre_deploy_qa.py`, `tests/test_quality_gates.py`
- **Verify-smoke:** `python -m pytest tests/test_quality_gates.py`

### Final Wave

#### Task 7: Pre-deploy QA
- **Description:** Run the rehearsal, quality gate tests, intake tests, and full pre-deploy command.
- **Verify-smoke:** `python scripts/intake_flow_rehearsal.py`; `python -m pytest tests/test_quality_gates.py`; `python -m pytest tests/test_intake_logic.py tests/test_e2e_intake_flow.py`; `python scripts/pre_deploy_qa.py`
