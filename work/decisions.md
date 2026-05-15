# Current Decisions

## 2026-05-15 - Orchestrator Gate Stabilization

### Problem

Live fixes around Telegram intake caused user-visible regressions: cancelled
drafts could still be offered for resume, repeated clarifications could resend
the AC-box illustration, and manager/admin success captions started exposing
internal QA evidence. Those changes made progress slow and risky because one
fix could quietly break another visible workflow.

### Decision

Add `scripts/orchestrator_gate.py` as the executable stabilization gate and run
it from `scripts/pre_deploy_qa.py` before LLM quality and the full pytest suite.
The gate is the first automated stop for live intake regressions and product
readiness.

The gate checks:

- `scripts/product_orchestrator.py --all` reports all configured products ready.
- Delivery-city extraction regressions stay green.
- Cancelled drafts are not offered as unfinished requests.
- `/cancelall` reset behavior is covered by targeted intake tests.
- Manager success captions stay business-focused: КП, Google Sheets, YouGile.
- Internal acceptance/orchestrator evidence stays internal.
- AC-box illustration is sent only on the initial missing-data prompt, not on
  every clarification.

### Verification

Green commands at stabilization time:

- `python scripts\orchestrator_gate.py` - product readiness passed and targeted
  regression tests passed.
- `python scripts\pre_deploy_qa.py` - skill contracts, orchestrator gate, LLM
  quality, and full pytest suite passed.

### 2026-05-15 Follow-Up

The first live orchestrator cycle was applied to the Telegram phrase
`Сергиев посад`. It is now covered by
`tests/test_llm_mapping.py::test_extract_params_accepts_live_sergiev_posad_reply`
and included in `scripts/orchestrator_gate.py`.

The `/cancelall -> new request -> ready intake` chain is covered by
`tests/test_intake_logic.py::test_cancelall_then_new_ready_intake_does_not_offer_cancelled_draft`
and included in `scripts/orchestrator_gate.py`.

The first small product-specific FSM cleanup moved AC-box illustration
selection from `bot/handlers/intake.py` into
`bot/products/intake_rules.py::illustration_for_missing`.

Green commands after the follow-up:

- `python scripts\orchestrator_gate.py` - product readiness passed and 9
  targeted regression tests passed.
- `python scripts\pre_deploy_qa.py` - skill contracts, orchestrator gate, LLM
  quality, and full pytest suite passed with 320 tests.

### Rule

User-facing Telegram text, reports, captions, and repeated media behavior are
stable product behavior. Any intentional change to them must be called out
before it is made. QA evidence for the orchestrator belongs in logs/admin
diagnostics, not in the manager's normal success report.
