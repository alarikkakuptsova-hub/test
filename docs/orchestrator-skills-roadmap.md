# Orchestrator and Skills Roadmap

> Created: 2026-05-14
> Status: working plan

## Goal

Turn the orchestrator from a task dispatcher into the owner of the result:

```text
understand task -> choose skills -> execute or delegate -> verify artifacts
-> send back for rework or accept -> record reusable patterns
```

The orchestrator must not report "done" only because an executor said so. A
task is done only after the relevant skill acceptance criteria and artifact QA
pass.

## Core Principles

- Skills are operational contracts, not just notes.
- The orchestrator reads the skill index first, then opens only the selected
  skills.
- Every selected skill must define triggers, inputs, outputs, acceptance
  criteria, and failure handling.
- Human review is reserved for product/business decisions, not first-line
  technical QA.
- Successful repeatable actions are captured first as patterns/decisions, then
  promoted into skills when they become reusable rules.

## Phase 1 - Skill Architecture

**Status:** completed 2026-05-14

Create the shared skill structure and discovery mechanism.

Deliverables:

- Add a skill index file.
- Define the required skill card format:
  - short description
  - when to use
  - inputs
  - outputs
  - workflow
  - acceptance criteria
  - failure handling
  - verification commands/tests
- Define how the orchestrator chooses skills without reading every full skill
  body.

Done when:

- A new task can be mapped to candidate skills from the index alone.
- Full skill text is required only after a skill is selected.

Completed deliverables:

- Added `.claude/skills/INDEX.md` as the discovery surface for available and
  planned skills.
- Added `.claude/skills/SKILL_TEMPLATE.md` with the required full skill body
  format.

## Phase 2 - Orchestrator Contract

**Status:** completed 2026-05-14

Update the orchestrator role so it owns acceptance, not only routing.

Deliverables:

- Update `product-add-orchestrator` and the add-product agent instructions.
- Require the orchestrator to read the skill index at task start.
- Require full reading of selected skills before execution.
- Require acceptance criteria checks before final response.
- Add `needs_rework`, `blocked`, `manual_required`, and `accepted` result
  states.
- Define the rework loop:

```text
done by executor -> checked by orchestrator -> not accepted -> rework
-> checked again -> accepted or blocked
```

Done when:

- The orchestrator cannot call a task complete when a selected skill's
  acceptance criteria failed.
- The final report includes selected skills, verification result, and blockers.

Completed deliverables:

- Updated `.claude/skills/product-add-orchestrator/SKILL.md` to require skill
  index discovery, selected skill reading, acceptance checks, result states,
  and a rework loop.
- Updated `.claude/agents/add-product/AGENT.md` to report selected skills,
  acceptance result, verification evidence, and blockers.

## Phase 3 - Skill: offer-drawing-insertion

**Status:** completed 2026-05-14

Create the skill for inserting manager-provided drawings into the commercial
offer.

Scope:

- Drawing image/PDF page selection handoff.
- Excel insertion into `МЕСТО_ЧЕРТЕЖА`.
- Fallback to visible placeholder text `место для чертежа`.
- Product fallback area for balcony/smoke-passage offers when no range or
  placeholder exists.
- Aspect ratio preservation and centered placement.
- PDF export.
- Verification that the drawing is visible in the final PDF.

Acceptance criteria:

- PDF exists and renders.
- Drawing is present when the manager provided one.
- Drawing is not visibly stretched.
- Drawing does not cover the offer table or important text.
- YouGile receives the drawing reference when a drawing exists.
- If insertion is impossible, the result is `blocked/manual_required`, not
  `done`.

Done when:

- The orchestrator can use this skill as the required checklist for any task
  involving a drawing.

Completed deliverables:

- Added `.claude/skills/offer-drawing-insertion/SKILL.md` with triggers,
  inputs, workflow, acceptance criteria, failure handling, and verification
  commands.

## Phase 4 - Skill: intake-field-extraction

**Status:** completed 2026-05-14

Create the skill for extracting and normalizing order fields from manager
messages.

This skill owns delivery-city recognition. Delivery city is a recurring
problem in every request, so it must not stay as an ad hoc follow-up question in
the intake handler. The orchestrator must treat "delivery city missing" as a
known extraction failure pattern and route it through this skill before the
request can move to calculation.

Scope:

- Object name.
- Client/company name.
- Delivery city:
  - detect city from the first manager message whenever possible;
  - normalize known city spellings and variants;
  - distinguish delivery city from object name, client address, and follow-up
    planning text;
  - ask one focused clarification only when the city cannot be determined;
  - capture new real manager phrasings as tests and skill notes.
- Desired delivery date.
- Quantity.
- Product-specific required parameters.
- Difference between desired delivery date and next-contact planning date.
- Critical field confirmation policy.
- Test fixture updates for new wording patterns.

Acceptance criteria:

- Delivery city is either extracted/normalized or explicitly requested before
  Excel/Sheets/YouGile steps.
- If the bot repeatedly asks for delivery city on normal requests, this is a
  skill failure, not expected manager work.
- Critical fields are either validated or explicitly re-asked.
- LLM values for critical fields are marked for manager confirmation.
- Known city/client/date patterns have deterministic tests.
- New extraction rules are covered in `test_llm_mapping.py` and/or
  `test_intake_logic.py`.

Done when:

- New successful extraction patterns are added to the skill and tests instead
  of staying only in chat history.
- Delivery-city recognition is handled by `intake-field-extraction`, with the
  orchestrator checking that every request has a city before final acceptance.

Completed deliverables:

- Added `.claude/skills/intake-field-extraction/SKILL.md` with delivery-city
  ownership, extraction workflow, acceptance criteria, failure states, and
  verification commands.

## Phase 5 - Skill: artifact-acceptance-qa

**Status:** completed 2026-05-14

Create the general acceptance skill for final artifacts.

Scope:

- PDF creation and renderability.
- Drawing presence when required.
- Google Sheets row/update.
- YouGile card creation.
- YouGile KPI PDF upload.
- YouGile drawing upload when a drawing exists.
- `operation_log` stages.
- Manager-facing completion report.

Acceptance criteria:

- Required local artifacts exist.
- Required external operations have `completed` or documented `already_exists`
  status.
- Missing optional artifacts are reported as warnings.
- Missing required artifacts block final delivery.
- Internal acceptance evidence stays in the QA report and must not leak into
  ordinary manager/admin-facing success messages.

Done when:

- The orchestrator runs this skill before telling the user that a flow is done.

Completed deliverables:

- Added `.claude/skills/artifact-acceptance-qa/SKILL.md` with artifact
  manifest, acceptance criteria, operation-log checks, failure states, and
  verification commands.

## Phase 6 - Roadmap Update

**Status:** completed 2026-05-14

Add a new official roadmap block after the current Wave 3 items.

Proposed block:

```text
3.8 Orchestrator Acceptance Gate
```

Content:

- Artifact manifest.
- Skill selection through the skill index.
- Acceptance gate.
- Rework loop.
- QA report.
- Skill memory.
- Human review only for business/product decisions.

Done when:

- `docs/improvement-roadmap.md` explicitly reflects that the orchestrator owns
  artifact acceptance.

Completed deliverables:

- Added `3.8 Orchestrator Acceptance Gate` to `docs/improvement-roadmap.md`
  after Wave 3 item `3.7`.
- Added the corresponding summary-table row.

## Phase 7 - Skill Memory

**Status:** completed 2026-05-14

Define how successful actions become reusable knowledge.

Rule:

```text
one-time discovery -> decision/pattern note
repeated or painful issue -> skill update
mandatory behavior -> acceptance criterion
```

Deliverables:

- Add this rule to project patterns.
- Define where new discoveries are recorded before becoming skills.
- Require the orchestrator to suggest skill updates after repeated successful
  fixes.

Done when:

- The project has a clear path from live issue -> documented pattern -> skill
  contract.

Completed deliverables:

- Added the skill memory rule to
  `.claude/skills/project-knowledge/references/patterns.md`.
- Defined where discoveries are recorded before becoming skill contracts.
- Required the orchestrator to suggest skill updates after repeated successful
  fixes or recurring failure modes.

## Phase 8 - Skill QA Automation

**Status:** completed 2026-05-14

Make skills part of the engineering quality gate.

Deliverables:

- Add a script that checks skill files for required sections.
- Add tests for the skill index.
- Add the skill QA check to `pre_deploy_qa.py` after the format stabilizes.

Done when:

- Broken or incomplete skill contracts are caught before final delivery.

Completed deliverables:

- Added `scripts/skill_contract_qa.py` to validate the skill index and required
  skill sections.
- Added `tests/test_skill_contracts.py`.
- Added skill contract QA to `scripts/pre_deploy_qa.py` before `llm_quality`.
- Updated quality gate tests to protect fail-fast order.

## Phase 9 - Runtime Artifact Acceptance Gate

**Status:** completed 2026-05-14

Make the live intake flow obey the artifact acceptance contract before marking
an order complete.

Deliverables:

- Run runtime artifact acceptance before `completed` status.
- Return `artifact_acceptance` + retry when required artifacts or operation
  stages are missing.
- Include selected runtime skills and acceptance result in the internal result
  payload.
- Keep manager/admin-facing success reports business-focused: КП, Google
  Sheets, and YouGile only, with no internal request IDs, UUIDs, selected
  skills, or orchestrator/acceptance wording unless explicitly approved.
- Add retry regression for acceptance gaps, proving that retry repairs the
  missing artifact without duplicating completed external stages.

Done when:

- A missing required PDF blocks completion even if external calls returned
  success.
- A drawing-backed request requires the YouGile drawing stage.
- Retry after an acceptance gap can regenerate the missing PDF and reuse CRM,
  Sheets, YouGile card, and YouGile PDF upload.

Completed deliverables:

- Added `_accept_order_artifacts()` to the intake runtime path.
- Internal completion payload now includes `selected_skills`,
  `acceptance_result`, artifact manifest, and warnings.
- `artifact_acceptance` errors notify admins with blockers, selected skills,
  warnings, and retry affordance.
- Added targeted regressions in `tests/test_intake_logic.py`.
- Added PDF render QA for runtime artifact acceptance: first-page render is
  required through PyMuPDF; missing renderer is an acceptance blocker because
  PyMuPDF is a declared runtime dependency.
- Added drawing selection/source evidence to the artifact manifest, with a
  visible warning when selection evidence is missing.
- Added final-PDF drawing visual smoke-check: when rendering/image tooling is
  available, missing drawing evidence blocks completion with
  `drawing_not_visible_in_pdf`.
- Added Excel sidecar artifact manifest for drawing placement; runtime
  acceptance blocks if Excel reports that the drawing was not inserted.
- Added placement QA for drawing sidecar evidence: outside-anchor placement and
  aspect-ratio distortion block completion.
- Added semantic overlap QA for declared forbidden content zones in the Excel
  sidecar manifest.

## Phase 10 - Faraday Research Handoff Contract

**Status:** completed 2026-05-14

Make Faraday interaction explicit in the product/add-product orchestrator
contract instead of leaving it as an implicit accepted researcher name.

When to use Faraday:

- The requester explicitly asks to use Faraday.
- Faraday is selected as the external research source for the phase.
- Product wording, aliases, or adjacent categories are too broad/ambiguous for
  local project knowledge and need an external research pass.

How the orchestrator uses Faraday:

- Faraday performs alias/product wording research only.
- Faraday does not edit code, approve business rules, or decide final aliases.
- The orchestrator receives an `alias_research` handoff with `researcher:
  Faraday`, `strong_aliases`, `selected_aliases`, risky/medium candidates,
  sources, and recommendation.
- The orchestrator blocks acceptance when `ProductConfig.aliases` are not
  backed by `alias_research.selected_aliases`.

Completed deliverables:

- Updated product-add orchestrator skill and add-product agent instructions.
- Updated product alias researcher output contract to mention Faraday handoff.
- Updated generated product interview text to name Faraday as an allowed
  research handoff.

## Phase 11 - Closure `/done` Handoff

**Status:** completed 2026-05-14

Make the project closure step explicit in the orchestrator plan.

When to run:

- After implementation and targeted checks are green.
- After `python scripts/pre_deploy_qa.py` is green.
- Before declaring the phase complete or preparing a git commit.

Required handoff:

- Run `/done` according to `CLAUDE.md`.
- `/done` runs `documentation-reviewer` and `completeness-validator`.
- Documentation review updates project knowledge references that changed
  behavior depends on.
- Completeness validation confirms selected skills, acceptance result,
  verification evidence, warnings, blockers, and remaining manual/live checks.
- If `/done` finds stale docs, missing tests, or incomplete acceptance
  evidence, the orchestrator returns to `needs_rework` instead of closing the
  phase.

Completed deliverables:

- Added the closure handoff to the roadmap.
- Added project-knowledge pattern for `/done` before final phase acceptance.

## Suggested Execution Order

1. Create the skill index and skill template.
2. Update orchestrator instructions to use the skill index and acceptance
   states.
3. Create `offer-drawing-insertion`.
4. Create `artifact-acceptance-qa`.
5. Create `intake-field-extraction`.
6. Update the official improvement roadmap with `3.8 Orchestrator Acceptance
   Gate`.
7. Add the skill memory rule to project patterns.
8. Add automated skill structure checks.

## Current Old-Plan Context

Already present:

- Product orchestrator module.
- Product orchestrator CLI.
- Add-product agent instruction.
- Product add orchestrator skill.
- Drawing selector agent instruction.
- LLM quality agent instruction.
- Product registry and product readiness checks.

Still incomplete or needing strengthening:

- Full `/add-product` pipeline as executable automation.
- Full FSM restoration after restart.
- Automatic test generation for new product contracts.
- Full FSM behavior moved out of product-specific intake code.
- Broader real-workbook forbidden-zone coverage for every active calculator.
