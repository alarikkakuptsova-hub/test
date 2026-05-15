# Skill Index

> Purpose: choose candidate skills before reading full skill bodies.
> Read this file at the start of orchestration work, then open only the
> `SKILL.md` files for selected available skills.

## Selection Rule

1. Match the task against `when_to_use`, `triggers`, and `owns`.
2. Select all skills that own required acceptance criteria for the task.
3. Open the full skill body only for selected skills with `status: available`.
4. If a matching skill is `planned`, record the gap and use the closest
   available project knowledge or roadmap contract. Do not pretend the skill
   acceptance gate exists yet.
5. If no skill matches, use `project-knowledge`, record the missing skill or
   pattern candidate, and continue only when the task is otherwise safe.

## Required Skill Card Format

Every skill in this index must expose enough information for candidate
selection without requiring the full skill body:

- `name`
- `status`: `available` or `planned`
- `path`
- `short_description`
- `when_to_use`
- `owns`
- `inputs`
- `outputs`
- `acceptance_summary`
- `failure_handling`
- `verification`

Full skill bodies must follow [SKILL_TEMPLATE.md](SKILL_TEMPLATE.md).

## Available Skills

### project-knowledge

- `status`: `available`
- `path`: `.claude/skills/project-knowledge/SKILL.md`
- `short_description`: Project architecture, conventions, workflow, testing,
  deployment, and business rules.
- `when_to_use`: Any task needing repository context, project standards,
  business process rules, or historical decisions.
- `owns`: Project facts and documented conventions.
- `inputs`: Task goal and relevant project area.
- `outputs`: Specific reference files and rules to apply.
- `acceptance_summary`: The implementation or answer follows documented
  project conventions and cites the specific reference when needed.
- `failure_handling`: If a project fact is missing or contradictory, mark the
  task blocked or ask for the missing business decision.
- `verification`: Read the relevant reference files before changing behavior.

### product-add-orchestrator

- `status`: `available`
- `path`: `.claude/skills/product-add-orchestrator/SKILL.md`
- `short_description`: Controlled product onboarding and product contract
  changes through ProductConfig, fixtures, alias/Faraday research handoffs,
  extraction checks, and QA gates.
- `when_to_use`: Adding/changing calculator products, product aliases, product
  extraction, product fixtures, calculator variants, or `/add-product` flow.
- `owns`: Product onboarding state, required product facts, product scaffold
  validation, and product-readiness acceptance.
- `inputs`: Product name/spec, confirmed business facts, calculator metadata,
  aliases or `alias_research` handoff, fixtures, and registry context.
- `outputs`: ProductConfig-ready contract, changed files list, verification
  results, unresolved questions, and final product readiness status.
- `acceptance_summary`: Product metadata lives in ProductConfig, aliases are
  backed by product-alias-researcher/Faraday handoff, fixtures and extraction
  are covered, required calculator files are visible, user-facing Telegram
  output stayed stable or was explicitly approved, and product QA gates pass or
  blockers are documented.
- `failure_handling`: Unknown product facts, ambiguous business rules, missing
  calculators, or failed gates produce `blocked`/awaiting-confirmation rather
  than a completed product change.
- `verification`: `python scripts/product_orchestrator.py ...`,
  `python scripts/llm_quality.py`, `python scripts/pre_deploy_qa.py`, then
  `/done` closure handoff before declaring the phase complete.

## Available Workflow Skills

### offer-drawing-insertion

- `status`: `available`
- `path`: `.claude/skills/offer-drawing-insertion/SKILL.md`
- `short_description`: Insert manager-provided drawings into commercial offers
  and verify drawing visibility in the exported PDF.
- `when_to_use`: A request includes, changes, selects, inserts, uploads, or
  validates a drawing/image/PDF page for a commercial offer.
- `owns`: Drawing selection handoff, Excel placement, fallback areas, aspect
  ratio preservation, PDF export visibility, and drawing references in YouGile.
- `inputs`: Manager drawing files, selected page/image, product type, workbook
  drawing anchors/placeholders, and expected offer PDF.
- `outputs`: Workbook/PDF with visible drawing, YouGile drawing reference, or
  a documented blocked/manual-required result.
- `acceptance_summary`: Drawing is present when provided, not visibly
  stretched, does not cover important content, and final PDF renders.
- `failure_handling`: Missing anchors, unreadable drawings, or unverifiable PDF
  output must become `blocked`/`manual_required`, not `done`.
- `verification`: PDF render check, drawing visibility check, Excel placement
  tests, YouGile attachment status.

## Intake Skills

### intake-field-extraction

- `status`: `available`
- `path`: `.claude/skills/intake-field-extraction/SKILL.md`
- `short_description`: Extract and normalize order fields from manager
  messages, including delivery city ownership.
- `when_to_use`: Intake parsing, deterministic/LLM extraction, field
  confirmation policy, delivery city recognition, critical fields, and new
  manager wording fixtures.
- `owns`: Object, client, delivery city, delivery date, quantity,
  product-specific required params, critical field confirmation, and extraction
  regression tests.
- `inputs`: Manager message text/voice transcript, product context, known city
  aliases, ProductConfig critical fields, and existing extraction fixtures.
- `outputs`: Validated order fields with source/reason metadata, focused
  clarifications for missing fields, and test/fixture updates for new patterns.
- `acceptance_summary`: Delivery city is extracted/normalized or requested
  once before Excel/Sheets/YouGile; repeated city prompts on normal requests are
  extraction failures; critical fields are validated or marked for confirmation.
- `failure_handling`: Ambiguous, conflicting, or invalid critical fields are
  re-asked; repeated normal-city misses are recorded as extraction gaps.
- `verification`: `tests/test_llm_mapping.py`, `tests/test_intake_logic.py`,
  and `python scripts/llm_quality.py`.

### intake-flow-rehearsal

- `status`: `available`
- `path`: `.claude/skills/intake-flow-rehearsal/SKILL.md`
- `short_description`: Deterministic pre-deploy QA assistant that rehearses
  five intake-flow scenarios against real handlers with mocked external
  services.
- `when_to_use`: Pre-deploy intake rehearsal, or changes touching intake
  completion, cancel, retry, artifact acceptance, PDF generation, Excel fake
  export, or operation-log behavior.
- `owns`: Five rehearsal scenarios, mock/real boundary, PDF/Excel harness
  expectations, structural assertions, and non-coverage notes.
- `inputs`: Real dispatcher/handlers, in-memory SQLite, synthetic updates or
  direct intake state, mocked Telegram/Sheets/YouGile/Ollama/Excel services,
  and temporary PDF/drawing artifacts.
- `outputs`: PASS/FAIL scenario report, process-level red/green result,
  operation-log evidence, artifact evidence, and blockers.
- `acceptance_summary`: All five scenarios run, missing PyMuPDF hard-fails,
  external services are mocked, real acceptance logic is used, and assertions
  avoid Telegram UX copy.
- `failure_handling`: Scenario failures are reported but do not stop later
  scenarios; any failure makes the rehearsal process exit non-zero.
- `verification`: `python scripts/intake_flow_rehearsal.py`,
  `python -m pytest tests/test_quality_gates.py`,
  `python -m pytest tests/test_intake_logic.py tests/test_e2e_intake_flow.py`,
  and
  `python scripts/pre_deploy_qa.py`.

## Artifact QA Skills

### artifact-acceptance-qa

- `status`: `available`
- `path`: `.claude/skills/artifact-acceptance-qa/SKILL.md`
- `short_description`: Final artifact and external-operation acceptance gate
  before reporting a flow as complete.
- `when_to_use`: Final verification for commercial offers, PDFs, Excel files,
  Google Sheets updates, YouGile cards/uploads, and manager completion reports.
- `owns`: Artifact manifest, required local files, external operation states,
  user-facing output stability, warnings for optional artifacts, and blockers
  for missing required artifacts.
- `inputs`: Request draft, operation log, expected artifacts, generated files,
  Sheets row result, YouGile card/upload results, and manager report text.
- `outputs`: Accepted/blocked/manual-required QA status with internal evidence,
  user-facing output stability result, and remaining warnings.
- `acceptance_summary`: Required artifacts exist, required external operations
  are completed/already-exist, ordinary manager/admin success reports do not
  leak internal IDs/acceptance evidence, and missing required artifacts block
  completion.
- `failure_handling`: Missing required artifacts or failed external operations
  produce rework or `blocked`; optional misses are reported as warnings.
- `verification`: PDF renderability, filesystem checks, operation_log status,
  Sheets/YouGile result status, and final report review.
