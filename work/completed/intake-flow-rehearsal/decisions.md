# Decisions Log: intake-flow-rehearsal

Agent reports on completed tasks. Each entry is written by the agent that executed the task.

---

<!-- Entries are added by agents as tasks are completed.

Format is strict — use only these sections, do not add others.
Do not include: file lists, findings tables, JSON reports, step-by-step logs.
Review details — in JSON files via links. QA report — in logs/working/.

## Task N: [title]

**Status:** Done
**Commit:** abc1234
**Agent:** [teammate name or "main agent"]
**Summary:** 1-3 sentences: what was done, key decisions. Not a file list.
**Deviations:** None / Deviated from spec: [reason], did [what].

**Reviews:**

*Round 1:*
- code-reviewer: 2 findings → [logs/working/task-N/code-reviewer-1.json]
- security-auditor: OK → [logs/working/task-N/security-auditor-1.json]

*Round 2 (after fixes):*
- code-reviewer: OK → [logs/working/task-N/code-reviewer-2.json]

**Verification:**
- `npm test` → 42 passed
- Manual check → OK

-->

## Task 1: Build intake-flow-rehearsal assistant

**Status:** Done
**Commit:** pending
**Agent:** main agent + delegated worker
**Summary:** Created `intake-flow-rehearsal` as a separate deterministic QA assistant, not runtime orchestrator logic. Added the skill contract, research notes, shared harness helpers, standalone rehearsal executor, and pre-deploy gate wiring between orchestrator readiness and LLM quality.
**Deviations:** Dispatcher-level `dp.feed_update()` was not used in the first implementation; the assistant drives the stable public intake continuation path (`continue_after_params`) with real runtime acceptance. This keeps the first gate deterministic and aligned with existing E2E tests; Dispatcher feed can be added as a later hardening task. Safe shared fakes were migrated to `tests/_intake_harness/`; PDF helpers that intentionally depend on fake `fitz` remain local to `test_intake_logic.py`.

**Reviews:**

*Round 1:*
- delegated worker: OK -> research, skill contract, PDF/Excel helpers

**Verification:**
- `python scripts\intake_flow_rehearsal.py` -> 5/5 PASS
- `python -m pytest --basetemp=tests_artifacts\quality-gates tests\test_quality_gates.py` -> 13 passed
- `python -m pytest --basetemp=tests_artifacts\intake-target tests\test_intake_logic.py::test_retry_after_artifact_acceptance_gap_regenerates_pdf_only tests\test_intake_logic.py::test_continue_after_params_stops_when_cancelled_during_processing tests\test_e2e_intake_flow.py` -> 3 passed
- `python scripts\skill_contract_qa.py` -> passed
- `python C:\Users\user\.codex\skills\.system\skill-creator\scripts\quick_validate.py .claude\skills\intake-flow-rehearsal` -> Skill is valid
- `python scripts\pre_deploy_qa.py` -> passed, including 325-test full suite
- `python -m pytest --basetemp=tests_artifacts\intake-logic tests\test_intake_logic.py` -> 92 passed
- `python -m pytest --basetemp=tests_artifacts\e2e-harness tests\test_e2e_intake_flow.py` -> 1 passed
- `python -m pytest --basetemp=tests_artifacts\rehearsal-runner tests\test_intake_flow_rehearsal.py` -> 3 passed

## Task 2: Apply developer-2 review polish

**Status:** Done
**Commit:** pending
**Agent:** main agent
**Summary:** Applied review polish without forking the implementation: recorded the visual threshold value, clarified acceptance handling of `already_exists` versus retry `skipped` rows, confirmed dead Excel helper code was already absent, and documented the PDF fixture geometry coupling.
**Deviations:** None

**Reviews:**

*Round 1:*
- developer-2 review: 4 polish items -> applied/confirmed

**Verification:**
- `python scripts\intake_flow_rehearsal.py` -> 5/5 PASS
- `python -m pytest --basetemp=tests_artifacts\rehearsal-runner tests\test_intake_flow_rehearsal.py` -> 3 passed
- `python -m pytest --basetemp=tests_artifacts\e2e-harness tests\test_e2e_intake_flow.py` -> 1 passed

## Task 3: Harden orchestrator gate basetemp on Windows

**Status:** Done
**Commit:** pending
**Agent:** main agent
**Summary:** Replaced the fixed `tests_artifacts/orchestrator-gate` pytest basetemp with a per-process path so stale Windows handles cannot block `orchestrator_gate` before tests run. Added best-effort cleanup for old per-process `orchestrator-gate-*` directories without touching the legacy locked fixed directory.
**Deviations:** None

**Reviews:**

*Round 1:*
- main agent: OK

**Verification:**
- `python -m pytest --basetemp=tests_artifacts\quality-gates tests\test_quality_gates.py` -> 14 passed
- `python scripts\orchestrator_gate.py` -> passed; targeted pytest used `tests_artifacts/orchestrator-gate-<pid>`
- `python scripts\pre_deploy_qa.py` -> passed, including rehearsal 5/5 and 325-test full suite
