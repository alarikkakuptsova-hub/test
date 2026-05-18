# Patterns & Conventions

Coding conventions, development workflow, and project-specific practices.
For universal coding standards, see `~/.claude/skills/code-writing/references/universal-patterns.md`.

---

## Project-Specific Code Patterns

### Roadmap continuation rule
When working inside an approved roadmap wave, do not stop after completing a
substep. After every green QA or completed implementation slice, choose the next
roadmap-aligned step, briefly tell the user what it is, and continue working.

Stop only at an explicit approval/input gate: user confirmation, missing
business rule, credentials/access, external model/tool choice, real external
side effects, or any change that would deviate from `docs/improvement-roadmap.md`.
If a gate is reached, state the exact decision needed and wait. Otherwise keep
moving without requiring the user to prompt "what next?".

### Explicit user questions
When the workflow reaches a user decision point, ask a clear direct question
instead of only describing state. The question must name the proposed action and
the consequence, for example: "Commit this green slice now?" after a successful
gate run with uncommitted changes.

After a meaningful implementation slice has green `orchestrator_gate` or
`pre_deploy_qa`, the orchestrator must explicitly ask whether to commit the
stable snapshot, unless the user already asked to commit or forbade commits.
Do not leave the user to infer that a commit is needed from `git status`.

If a committed or uncommitted code change affects the running live Telegram bot,
explicitly tell the user that the already-running polling process will not pick
it up until the bot is restarted. When the user asks to apply the fix in live,
include the restart as a required step instead of assuming the user knows it.

### Skill memory rule
Reusable knowledge moves through this path:

```text
one-time discovery -> decision/pattern note
repeated or painful issue -> skill update
mandatory behavior -> acceptance criterion
```

Record one-time discoveries in the relevant project knowledge reference or a
decision note first. When the same issue repeats, or a fix is painful enough
that forgetting it would create real risk, update the owning skill contract and
its `.claude/skills/INDEX.md` card. When the behavior becomes mandatory for
acceptance, promote it into that skill's acceptance criteria.

The orchestrator should suggest a skill update after repeated successful fixes,
new recurring manager wording, recurring artifact QA gaps, or any failure mode
that should be blocked automatically next time.

### Phase backlog intake
Small improvements discovered between active phases live in `work/backlog.md`.
The orchestrator reads this file at the start of every new phase, while forming
the phase plan.

For each backlog item, classify it as:

- `include`: pull into the current phase plan because it supports the phase
  goal or removes a near-term blocker.
- `leave`: keep in `work/backlog.md` because it is valid but out of scope for
  the current phase.
- `drop`: remove or mark obsolete because it is duplicated, solved, or no
  longer desirable.

Do not interrupt an active phase only because a small backlog item exists.
Backlog review happens at phase boundaries unless the item is a blocker for the
current acceptance criteria.

### Faraday research handoff
Faraday is an allowed external research handoff for product alias/product
wording research in `/add-product`. Use Faraday when the requester explicitly
asks for it, when Faraday is selected as the phase research source, or when
product wording is broad/ambiguous enough that local project knowledge and
existing aliases are insufficient. Faraday returns evidence and candidates; the
orchestrator still owns acceptance and must keep risky adjacent-category terms
out of `ProductConfig.aliases` until the user confirms them.

The expected handoff is `alias_research` with `researcher: Faraday`,
`strong_aliases`, `selected_aliases`, risky/medium candidates when found,
sources, and recommendation. Product spec acceptance blocks if
`ProductConfig.aliases` are not backed by `selected_aliases`.

### Closure `/done` handoff
After a feature implementation and green `python scripts/pre_deploy_qa.py`,
the orchestrator must run `/done` before declaring the phase complete or
preparing a commit. `/done` is the project closure gate from `CLAUDE.md`: it
runs `documentation-reviewer` and `completeness-validator`, updates relevant
project knowledge, and archives the feature result. If documentation or
completeness checks find gaps, the orchestrator returns to `needs_rework`.

### aiogram FSM
All multi-step flows (order intake, date selection, digest rescheduling) use aiogram FSM states. State classes live in `bot/states.py`. Handlers register against specific states to avoid message collisions between concurrent users.

### User-facing output stability
Do not change manager/admin-facing successful order reports without explicit user approval. The normal success report should stay focused on the business-visible results only: КП, Google Sheets, and YouGile. Do not expose internal `request_id`, orchestrator/acceptance wording, UUIDs, or debug identifiers in the ordinary successful report.

If a change will alter message wording, add new report lines, add images, or otherwise change what managers/admins see in Telegram, call it out before shipping it. Product illustration images may be used as an initial clarification aid, but repeated follow-up clarifications should not resend the same image unless the user explicitly asks for it.

### Sequential STT → LLM execution
faster-whisper and Ollama must NOT run simultaneously — 8 GB RAM constraint. Use `bot.locks.stt_llm_queue` to serialize heavy inference calls across users. `stt_llm_lock` remains an alias to the queue lock for compatibility.

Managers should see a queue-aware message when another inference job is already processing.

### Product contracts
Do not duplicate product metadata across services. Product aliases, required params, Excel cell maps, defaults, YouGile columns, calculator filenames, calculator-card titles, and config-shaped intake FSM behavior live in `bot/products/registry.py`.

Config-driven FSM behavior includes:
- `quantity_param` for copying the common order quantity into calculator params
- `normalize_length_param` for converting meter inputs into millimeters before confirmation/export
- `length_routing` for product switches such as long balcony railings -> smoke passages
- `defaults_confirmation_fields` for products that need a keep/change defaults step

`llm.py`, `excel.py`, and `yougile.py` should import product maps from the registry.

Product-specific intake behavior that is too rich for `ProductConfig` lives in `bot/products/intake_rules.py` and is registered in `PRODUCT_RULES`. `bot/handlers/intake.py` should call that rule registry instead of branching on concrete product business rules.

For new products, follow `.claude/skills/product-add-orchestrator/SKILL.md` and `.claude/agents/add-product/AGENT.md`: interview for the full `ProductConfig`, add fixtures for every required param, run `python scripts/llm_quality.py`, then update project knowledge. The orchestrator routes and verifies; it must not invent product business rules without confirmed input.

Generated product intake fixtures live in `bot/products/fixtures.py`. They build one structured manager request per `ProductConfig`, and feed both LLM pre-extraction tests and intake FSM tests. When adding a new required param name, add its sample value there first.

Use `python scripts/add_product_scaffold.py --example` to get the JSON shape for a new product, then `python scripts/add_product_scaffold.py path/to/product.json` to validate it and print the `ProductConfig` block. Exit code `2` means the product spec is structurally valid, but `bot/products/fixtures.py` needs examples for new required param names.

Use `python scripts/product_orchestrator.py --interview "<display name>"` to start product onboarding with the required interview assignment. Then use `python scripts/product_orchestrator.py --add-product path/to/product.json` as the preferred candidate handoff before adding it to the registry. It validates the JSON spec and prints the `ProductConfig` scaffold, checklist, `Test plan`, selected skills, acceptance result, blockers, and next commands. `--spec path/to/product.json` remains a lower-level alias and also exits non-zero for non-ready candidates. Use `python scripts/product_orchestrator.py [product_id|display_name|alias]` for an executable product-readiness pass, or `python scripts/product_orchestrator.py --all` to check every registered product. The default test product is `ac_boxes` (`Короба кондиционеров`). The checks validate the registry contract, generated fixtures, deterministic extraction, calculator file presence, and ProductConfig scaffold roundtrip. The `Test plan` block is a developer handoff only; it does not auto-write files into `tests/`.

Shared product color parsing lives in `bot/products/colors.py` and applies to every product. Common voice names map to RAL codes, for example `белый -> 9003`, `графит -> 7024`, `шоколад -> 8017`, `черный -> 9005`. Unknown color names must be clarified to a RAL code instead of guessed.

Drawing handling is shared for every product. The bot asks whether a drawing exists, accepts image/PDF, uses `.claude/agents/drawing-selector/AGENT.md` to choose the product-relevant page or image, inserts the selected image into Excel named range `МЕСТО_ЧЕРТЕЖА` when the calculator has that range, and writes attachment references to YouGile Description. Multi-page PDFs require an Ollama vision-capable model for automatic selection; otherwise the manager chooses from previews.

Confirmed interview rules for `ac_boxes` live in `.claude/skills/project-knowledge/references/ac-boxes-interview.md`. Use that file as the source of truth before implementing коробов кондиционеров behavior.

### Excel COM is blocking
xlwings COM calls are synchronous and blocking. Run them in `asyncio.get_event_loop().run_in_executor(None, ...)` to avoid blocking the bot event loop.

### Named range `МЕСТО_ЧЕРТЕЖА`
Some Excel calculators have a named range `МЕСТО_ЧЕРТЕЖА` on the КП sheet. AC-box calculators instead expose a visible placeholder text `место для чертежа` in a merged КП area. The drawing insertion code first finds the named range, then falls back to that placeholder text/merged area. Drawings must preserve image proportions and be centered with padding. If neither exists, do not fail КП generation: log a warning, skip in-workbook drawing insertion, and keep the YouGile drawing upload path.

### Google Sheets color encoding
Cell background colors carry business meaning — never set them arbitrarily:
- **Gray + date** = task is planned
- **Red + date** = task is priority
- **Yellow + date** = task is in progress
- **Green + date** = task is done
- **White + date** = КП was created by the bot; it is not treated as an active digest task unless manually colored as a task status

### Intake FSM: special fields vs params dict
Common business fields are stored as **dedicated FSM state keys**, not inside the `params` dict: `object_name`, `client_name`, `client_phone`, `quantity`, `delivery_date`, and `delivery_city`. All product-specific calculator parameters go into `params`. `PARAM_QUESTION` dict in `bot/handlers/intake.py` maps these field names to human-readable follow-up questions; `_question_for()` falls back to the raw field name if missing.

Additional FSM state keys set by `start_intake_flow()`:
- `llm_critical_fields` — list of field names that were filled by LLM and belong to `product_config.critical_fields`; used by `_render_order_summary()` to append `(авт.)` to those lines so the manager knows to double-check them before confirming.

### Intake edit flow
The confirmation button `confirm_edit` must not clear the active request.
Instead, it shows all common order fields and product params with buttons. After
the manager chooses a field, the bot accepts the new value by text or voice,
updates only that field, re-runs confirmation validation, and returns to the
order summary. Product-specific enum fields may use focused buttons, for example
`ac_boxes` uses `С удлинителем` / `Без удлинителя` when editing
`тип_короба`.
If an AC-box request omits `тип_короба`, the bot must default it to
`С удлинителем`, tell the manager that the default was applied, and then ask
for `толщина_фасада` when missing. Do not ask the manager to choose the variant
just because it was omitted.

### YouGile column routing
Product type → column UUID mapping is static product config in `bot/products/registry.py`, not discovered at runtime.

### Extraction policy
Deterministic extraction runs before LLM and returns `ExtractedField` values with source/reason metadata. LLM should fill only missing fields and must not overwrite deterministic values.

`extract_params()` returns a dict that includes an `extracted_fields` key — a `dict[str, ExtractedField]` carrying per-field source/validated/reason for the policy table. Callers outside the extraction pipeline do not need to read it; `start_intake_flow()` consumes it automatically.

Text intake buffers consecutive manager messages for a short window before parsing. Treat forwarded client fragments from the same manager as one request, then run resume/product detection on the combined text.

If deterministic/LLM extraction cannot identify a product, do not reject the request immediately. Store the collected text in FSM and let the manager choose the product by button, text, or voice; after the product is resolved, re-run extraction with that product as forced context. Ambiguous adjacent-category words such as `корзина`/`корзины` should use this clarification flow instead of being silently mapped to AC boxes.

`should_confirm(field, field_name, product_config)` decides what to do with each extracted field:
- `validated=False` or `reason in {ambiguous, conflict, invalid_format}` → field is added to `missing` even if it has a value; manager is re-asked.
- `source=llm`, `validated=True`, and `field_name in product_config.critical_fields` → field is collected into FSM state key `llm_critical_fields` and rendered with `(авт.)` in the order confirmation summary so the manager can spot-check it before sending.
- All other validated fields → accepted silently.

### Request checkpoints
Before Excel starts, save a SQLite draft with validated params and order metadata. External writes append to `operation_log`; do not overwrite prior attempts.

If a manager sends a new text/voice message while a non-completed draft exists
for that user, the bot first offers `Продолжить` / `Новая заявка`. Choosing
`Продолжить` resumes the saved draft and reuses completed operation stages;
choosing `Новая заявка` starts intake from the pending message text.

Retries must reuse completed external operations:
- Contact creation/search uses operation stage `contact`, so retry/resume after a later failure does not create duplicate contacts.
- Sheets receives `request_id`, looks for an existing row, and returns it instead of inserting a duplicate.
- YouGile card creation and file attachments use separate operation stages: `yougile_card`, `yougile_pdf`, `yougile_drawing`.
- Excel completion is reused only while the exported PDF path still exists.

Runtime order completion must pass artifact acceptance before the request is
marked `completed`. The acceptance gate checks the selected runtime skills,
local PDF existence, required operation_log stages (`contact`, `excel`,
`sheets`, `yougile_card`, `yougile_pdf`, plus `yougile_drawing` when a drawing
exists), Sheets row, YouGile task id, and YouGile PDF URL. If acceptance fails,
the flow returns an `artifact_acceptance` error with retry instead of telling
the manager the КП is ready.

PDF acceptance requires render QA through PyMuPDF/`fitz`: the runtime opens the
PDF and renders the first page. Broken/non-renderable PDFs are
`artifact_acceptance` blockers. If the renderer is unavailable in the local
environment, the artifact report must include `pdf_render_unavailable:PyMuPDF`
as a blocker because `PyMuPDF` is a declared runtime dependency.

Drawing-backed acceptance should carry drawing evidence forward. Runtime
artifact manifests include `drawing_selection` when the upload/selection flow
provided it; if a drawing exists but selection evidence is missing, report
`drawing_selection_missing` as a warning. This is not yet a replacement for
future visual detection of the drawing inside the final PDF.

Final-PDF drawing visual QA now runs when PDF rendering and image tooling are
available. The runtime renders the offer page and performs a thumbnail
similarity smoke-check against the selected drawing image. If the drawing is not
found, `drawing_not_visible_in_pdf` blocks completion; if PyMuPDF is missing,
`drawing_visual_qa_unavailable:PyMuPDF` blocks completion. Other image-tooling
gaps record a visible `drawing_visual_qa_unavailable:*` warning.

Excel drawing insertion writes a sidecar artifact manifest next to the exported
PDF (`*.artifacts.json`). Runtime acceptance reads `drawing_excel_placement`;
if Excel reports `inserted: false`, completion is blocked with
`drawing_not_inserted_in_excel:*`. A missing sidecar for a drawing-backed order
is a visible warning until every export path reliably emits it.
Placement evidence is also checked for anchor bounds and aspect-ratio drift;
`drawing_excel_placement_outside_anchor` and
`drawing_excel_aspect_ratio_distorted` are completion blockers.
If Excel declares forbidden content zones in the sidecar manifest, drawing
placement must not intersect them; overlaps block completion with
`drawing_overlaps_offer_content:<zone>`.

Artifact-acceptance retry is a rework loop, not a new order. On retry,
completed external stages are reused; Excel is regenerated only when the local
PDF is missing, so the flow can repair the artifact gap without duplicating
CRM, Sheets, or YouGile objects.

Delivery-city extraction owns common delivery-context wording. Phrases like
`Доставка Хабаровск`, `Поставка на объект во Владивосток`, and `Отгрузка до
Артема` should resolve to `delivery_city` deterministically. A city-like word
inside an object name, for example `ЖК Владивосток`, must not be treated as the
delivery city unless delivery context is present.

Processing escape hatch: every manager-visible long processing message should
include a cancel action. If the manager cancels while an external step is
already running, the running call may finish, but the intake runtime must check
request status before starting the next step and before marking the request
`completed`.

---

## Git Workflow

### Branch Structure

- **`main`** — Stable, tested code. Merge from `dev` only after manual verification.
- **`dev`** — Active development. All feature work happens here.

### Testing Requirements

- **On commit:** Run unit tests for changed modules.
- **On merge to main:** Full test suite must pass.

### Security & Quality Gates

- **Pre-commit:** Do not commit `.env`, `*.key`, `credentials.json`, `data/contacts.db`, `calculators/*.xlsx`. All covered by `.gitignore`.
- Excel calculator files are large binaries — keep them in `calculators/` (gitignored) and document the filenames in architecture.md.

---

## Testing & Verification

### Test Infrastructure

- **Framework:** pytest + pytest-asyncio
- **Run:** `pytest tests/`
- **Quality gate:** `python scripts/pre_deploy_qa.py`
- **Orchestrator gate:** `python scripts/orchestrator_gate.py`
- **Auto orchestrator wrapper:** `python scripts/auto_orchestrator.py`
- **LLM/product gate:** `python scripts/llm_quality.py`
- **Local model comparison:** `python scripts/local_model_quality.py <ollama-model>`
- **LLM/product agent:** `.claude/agents/llm-quality/AGENT.md`
- `orchestrator_gate` runs `product_orchestrator.py --all` plus targeted
  regressions for delivery-city extraction, cancelled draft resume prompts,
  manager-facing success captions, and repeated product illustrations. Its
  targeted pytest run uses a per-process basetemp
  (`tests_artifacts/orchestrator-gate-<pid>`) so a stale Windows directory
  handle cannot fail the gate before tests run.
- `auto_orchestrator.py` is the lightweight changed-file wrapper around
  `orchestrator_gate`. It runs the gate when orchestrator, product, extraction,
  or product QA surfaces changed, skips unrelated docs/notes, and supports
  `--force` for phase-close checks.
- `intake_flow_rehearsal` runs `scripts/intake_flow_rehearsal.py`: a
  deterministic QA assistant that rehearses five intake scenarios (dry-run,
  full flow, drawing flow, cancel during processing, retry after an acceptance
  gap) against real handlers and runtime artifact acceptance with mocked
  external services. It drives the public `continue_after_params()` path, not
  raw Telegram updates. Contract: `.claude/skills/intake-flow-rehearsal/SKILL.md`.
- Shared intake test fakes — service recorder, fake bot state, PDF/Excel
  helpers, and scenario helpers — live in `tests/_intake_harness/` and are
  reused by both the rehearsal and the pytest suite.
- `pre_deploy_qa` first checks key documentation freshness (`docs/request-flow.md`, `work/completed/phase-1-mop/decisions.md`, and this `patterns.md`), then runs `scripts/skill_contract_qa.py`, `scripts/orchestrator_gate.py`, `scripts/intake_flow_rehearsal.py`, `scripts/llm_quality.py`, then the full test suite. `tests/test_quality_gates.py` protects this gate order and fail-fast behavior.
- Live and near-live failures are tracked in
  `docs/orchestrator-failure-registry.md`. A failure is not closed by a manual
  fix alone: it must be added to that registry and either covered by
  `scripts/orchestrator_gate.py`, covered by `scripts/pre_deploy_qa.py`, or
  explicitly marked as a manual blocker with a follow-up automation target.
- Do not offer or run a live Telegram verification until
  `python scripts/orchestrator_gate.py` is green. For phase/deploy readiness,
  use `python scripts/pre_deploy_qa.py` before live verification.
- **No test DB:** contacts.db replaced with in-memory SQLite in tests (`sqlite:///:memory:`)
- **No real Excel in tests:** xlwings calls mocked; test only the parameter-mapping logic
- **No real Sheets/YouGile in tests:** HTTP calls mocked with `aioresponses`

### Junior delegation

`scripts/delegate_junior.py` delegates small, allow-listed tasks to a junior
LLM worker. Use `JUNIOR_PROVIDER=ollama` and `JUNIOR_MODE=suggest` for private
project code: the local Ollama model returns a saved patch, but the senior
agent must review scope, diff, and tests before applying anything. The current
notebook-friendly default is `OLLAMA_JUNIOR_MODEL=qwen2.5:7b`, which is slow and
only suitable for tiny docs, checklist, and one-file helper/test drafts.

Junior delegation is local-only in committed project code. Do not add cloud LLM
providers to this path without explicitly revisiting the closed-loop project
rule. Junior artifacts live under `work/junior-runs/` and `work/junior-notes/`,
both gitignored.

`scripts/auto_junior.py` is the Phase 1 dispatcher for Sagan. Its assignment
registry lives at `scripts/junior/assignments.json` and may define only
review-note work: every `allow` entry must stay under `work/junior-notes/**`,
and assignments must not define a mode. `auto_junior --list` only detects
matching scopes and prints the explicit `--run` command; the pre-commit hook
uses this detect-only path as an advisory, non-blocking check. Junior registry,
PATH, or local tooling errors must not block commits. `auto_junior --run` always delegates with
`delegate_junior.py --mode suggest`, so Sagan produces a saved diff in
`work/junior-runs/<timestamp>/` for senior review rather than applying code.

### Agent Verification Methods

**Telegram Bot**
- **Method:** Send test messages directly to the bot in Telegram
- **Setup:** Bot must be running locally; use a personal Telegram account

**Google Sheets**
- **Method:** Read the target sheet via the API after bot action and assert cell values/colors
- **Setup:** Service account credentials in `.env`

### Real Flow Verification Log

- 2026-05-08: user verified real Telegram bot flow for `Ограждения для застеклённых лоджий` and `Ограждения для незадымляемых переходов`.
- Confirmed scope: intake, routing, Excel calculation, КП generation, Google Sheets write, and YouGile card/file writes.
- Retry duplicate-prevention is covered by targeted regression tests.
- Primary targeted retry coverage lives in `tests/test_intake_logic.py::test_retry_after_partial_external_success_reuses_completed_stages`: after Excel, Sheets, and YouGile card completed but PDF upload failed, retry skips completed stages and uploads only the missing PDF.
- Artifact acceptance retry coverage lives in `tests/test_intake_logic.py::test_retry_after_artifact_acceptance_gap_regenerates_pdf_only`: after external stages completed but the local PDF is missing, retry regenerates Excel/PDF and reuses CRM, Sheets, YouGile card, and YouGile PDF upload.
- Processing cancellation coverage lives in `tests/test_intake_logic.py::test_continue_after_params_stops_when_cancelled_during_processing`: after cancellation during a long step, the runtime returns `cancelled_manual` and does not start the next external operation.
- 2026-05-12: user verified the real Telegram flow for `Короба кондиционеров` after `b9aca79 Fix intake callback timeout handling`.
- Confirmed scope: order confirmation button, drawing decision, long Excel/Sheets/YouGile path, and manager-visible completion. The callback timeout bug was caused by answering Telegram callbacks after long external work; long callback handlers must call `callback.answer()` before Excel, Sheets, YouGile, or LLM-heavy work.
- Free-form/multiline deterministic parser coverage now handles compact AC-box dimensions (`1000х700х600`) and single-length balcony/smoke-passage requests (`3800 мм`). When product-required params are found, intake confirms or asks missing fields without waiting for Ollama.
- Delivery-context city coverage lives in `tests/test_llm_mapping.py::test_extract_delivery_city_from_delivery_context` and `tests/test_llm_mapping.py::test_extract_params_accepts_delivery_context_city_without_ollama`; these protect `Доставка Хабаровск`, `Поставка на объект во Владивосток`, and `Отгрузка до Артема` from becoming repeated city prompts.
- Ollama fallback timeout is configurable via `OLLAMA_TIMEOUT_SECONDS` and defaults to 300 seconds. On timeout/HTTP/JSON failure, intake returns the deterministic extraction result and continues to confirmation or missing-field questions when possible.
- 2026-05-13 local Ollama check: `qwen2.5:7b` was loaded and answered a short JSON prompt in about 25 seconds, while full live quality prompts still timed out at 300 seconds on CPU. Do not reduce `OLLAMA_TIMEOUT_SECONDS` below the observed short-prompt latency without a new local model check.
- The real multiline AC-box dry-run is protected by `tests/test_intake_logic.py::test_dry_run_freeform_multiline_ac_box_reaches_confirmation_without_ollama`; it must reach `confirm_order` without calling Ollama.
- 2026-05-13: user verified the freshly restarted real Telegram bot with the multiline AC-box request (`1000х700х600`); request `55` completed Excel, Google Sheets row `96`, and YouGile card `2092dac4-8ea6-490c-a9df-78846ef3e2b4`. Later live inspection showed that direct visible `yougile.com/user-data/...` URLs are flagged by Chrome/Safe Browsing, so card text must show clickable filenames rather than raw URLs.
- Vision-model selection for drawings/images is a separate decision gate; do not mix it with text-intake parser coverage.
- 2026-05-13 manager-level drawing test found that AC-box calculators lack `МЕСТО_ЧЕРТЕЖА` but contain the placeholder text `место для чертежа`; request `56` failed at Excel before the fallback was added. Follow-up polish fixed stretched drawing placement and repeated AC-box names in empty КП rows. This is covered by `tests/test_excel_service.py::test_insert_drawing_falls_back_to_placeholder_text`, `test_fit_drawing_to_anchor_preserves_aspect_ratio`, and AC-box КП row assertions.
- 2026-05-13 fresh live manager-level drawing test passed as request `57`: confirmation prompt, drawing upload, Excel with placeholder fallback, Sheets row `102`, YouGile card `92988156-d036-4118-a656-d7ed714b6eb9`, КП upload, drawing upload, and drawing-selection note all completed.
- Common object parsing applies to every product: `жк`, `ЖК`, `жилой комплекс`, and `дом` introduce `object_name` regardless of case. Known delivery cities may be standalone clarification lines; currently `Артем`/`Артём` normalize to `Артём` along with existing city patterns.
- Delivery-city recognition is owned by the intake field extraction surface. If a normal manager request repeatedly reaches a delivery-city clarification, treat that as an extraction gap to fix with deterministic patterns, fixtures, and the future `intake-field-extraction` skill. The orchestrator must not treat "always ask city" as acceptable steady-state behavior.
- 2026-05-15: the five intake live-checks (dry-run, full flow, drawing flow, cancel during processing, retry after an acceptance gap) are now automated as the `intake_flow_rehearsal` pre-deploy gate. Manual Telegram/Sheets/YouGile smoke is kept only as a rare release check, not a per-commit step.
- 2026-05-18: user approved the live AC-box input after `d096d20 Show AC box variant switch on initial prompt`. Confirmed scope: omitted `тип_короба` defaults to `С удлинителем`, the first missing-fields prompt shows a direct `Без удлинителя` button, and an ordered answer such as `570, 650, 900` is accepted as ширина / высота / глубина for `Размеры короба`.
- 2026-05-18: user approved the live balcony/client-city guard after `8c548c5 Prevent company names as delivery cities`. Confirmed scope: company-like answers such as `ООО Маринад` fill `client_name` only and do not become `delivery_city`; the bot continues to ask for `Город поставки`.

### User Verification Methods

**КП PDF content**
- **What to check:** Open the generated PDF, verify all filled parameters match input
- **Why agent can't:** No PDF content reading capability without extra tooling

**Excel formula recalculation**
- **What to check:** Open the calculator in Excel and confirm totals updated correctly
- **Why agent can't:** COM automation is fire-and-forget; formula output only visible in Excel

---

## Business Rules

### Google Sheets CRM flow after КП

The sheet "План МОП по СО (копия)" uses a 3-level hierarchy in column A:
- **Object row** (bold) — construction site name, e.g. "ЖК Семейный"
- **Contractor row** (non-bold) — company/client name, e.g. "ООО Ромашка"
- **Product row** (non-bold) — product description, e.g. "Ограждения для застеклённых лоджий"

When writing a new order:
1. Bot finds (or creates) the Object row matching `object_name` — inserts as bold at end if missing
2. Bot finds (or creates) the Contractor row under that object — inserts as non-bold if missing
3. Bot inserts a new Product row under the contractor with today's date in column **D** "КП" → white cell (= completed)
4. Bot asks: "When to plan Счет и Договор?"
5. Options: `+3 days` / `+7 days` / `+14 days` / `Custom date`
6. Bot writes chosen date in "Счет+Договор" column → gray cell (= planned)

### Morning digest logic

Digest reads task columns `E:P` from the real planning sheet. The column name is the task name.

**Section order:** Overdue (date < today, not green) → Today (date = today, not green).

Rows without a task date are not listed in Telegram. Missing dates are assigned manually in Google Sheets to keep the digest short.

**Digest button actions:**
- `✅ Выполнено` → cell turns green
- `📅 Перенести` → bot asks new date → gray cell updated with new date

### Evening digest logic

At 18:00 on weekdays the bot sends a digest of tasks marked green with today's date. This answers "what was done today" from the same planning sheet.

### Admin stats

`/stats [days]` renders a quick SQLite-backed business summary: total requests, KP created, errors, cancellations, top products, top managers, and known conversion gap. It does not call Sheets for conversion yet; the response explicitly says when conversion data is unavailable.

### Dry-run intake

`/dryrun <request text>` is admin-only. It runs LLM extraction, FSM validation, defaults, and summary rendering, then saves/completes a local draft without calling contacts, Excel, Sheets, or YouGile. Use it to test new product contracts and extraction fixtures without external side effects.

### Resume intake

`/resume [request_id]` restores an unfinished SQLite draft for the user into FSM state and calls `continue_after_params()`. Completed external operations are reused from `operation_log`, so retries should continue the remaining tail instead of duplicating Sheets rows or YouGile artifacts.

### YouGile card format

Each new order creates one card:
- **Title:** `{object_name} — {product_type}` (e.g. `ЖК Семейный — Ограждения для застеклённых лоджий`)
- **Column:** determined by product_type → column UUID mapping (see table below)
- **Description:** contact name + product type + params list
- **Documents:** `attach_offer_pdf` and `attach_drawing` upload files via `upload-file`, then write document notes in chat `textHtml` and task description as clickable filenames (`КП: <a href="uploaded_url"><filename></a>`). Do not publish raw visible URLs such as `КП: https://yougile.com/user-data/...`; the visible text must stay a readable filename.

No separate "manager task" is created in YouGile. Manager follow-up is tracked in Google Sheets (gray cells in the plan).

### Product → YouGile column mapping

| Product | Column UUID |
|---------|-------------|
| Реечные фасады | `a4e0fe0c-a6cc-43f0-b0dd-1758e9c60d26` |
| Реечные потолки | `8dff1230-29d0-4c15-84af-5ae2059419e8` |
| Ограждения для застеклённых лоджий | `86808840-3106-4634-a46b-97d3ca168940` |
| Короба кондиционеров | `9cb0136b-aba1-4d4a-910c-4e9ab8ef0578` |
| Ограждения для незадымляемых переходов | `86808840-3106-4634-a46b-97d3ca168940` |
| Ограждение СВАРКА | `3200a208-dff6-49d1-810e-be3081848f89` |
| КАЛЬКУЛЯТОРЫ | `04bf7880-997f-4c42-819e-92c9bb7824ab` |

Legacy aliases such as `Балконы / ограждения` and `Незадымляемые переходы` can appear in older Sheets rows and reports, but new bot output should use canonical product names from `bot/services/llm.py`.

### Manager-level edit UX

- Confirmation/edit menus should include product defaults that managers may need to change, not only fields originally present in the request. Balcony and `Ограждения для незадымляемых переходов` requests must expose `Высота общая` and `Цвет`.
- Manager-facing summaries must render Russian labels and values. Internal enum values such as `with_extension` are implementation details and must not appear in Telegram text.
- Every product flow asks whether a drawing exists before external writes. This includes normal confirmation, keeping defaults, and editing default height/color.
- If a КП workbook has no named drawing range and no visible drawing placeholder, balcony and `Ограждения для незадымляемых переходов` products use the right-side КП fallback drawing area. Keep the separate YouGile drawing upload, and show the uploaded document as a clickable filename in YouGile.
