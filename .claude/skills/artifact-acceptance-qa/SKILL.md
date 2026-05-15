---
name: artifact-acceptance-qa
description: Use before reporting a flow complete when local artifacts or external operation results must be accepted.
---

# Artifact Acceptance QA

## Short Description

Owns the final acceptance gate for generated artifacts and external operation
results. A flow is not complete until required artifacts exist, required
external operations are completed or reused, and blockers are reported.

## When To Use

- A commercial offer flow is about to be reported complete.
- PDF, Excel, Google Sheets, YouGile, or operation-log results need acceptance.
- A retry/resume path must prove completed external operations were reused.
- A drawing exists and final artifacts must include/upload it.
- The manager-facing completion report needs evidence, warnings, or blockers.
- A change touches manager/admin-facing completion text, report captions,
  images, or visible Telegram output.

## Inputs

- Request draft and current FSM/order metadata.
- Expected artifact manifest for the product flow.
- Generated Excel/PDF file paths.
- Drawing-required flag and drawing file/upload state.
- `operation_log` stages and statuses.
- Google Sheets row/update result.
- YouGile card, PDF upload, and drawing upload results.
- Manager-facing final report text.
- Any explicit user approval for intentional manager/admin-visible wording,
  image, or report changes.

## Outputs

- Acceptance result: `accepted`, `needs_rework`, `blocked`, or
  `manual_required`.
- Artifact QA report with required evidence.
- Warnings for optional missing artifacts.
- Blockers for missing required artifacts or failed external operations.
- Rework targets when a retry can fix the failure.
- User-facing output stability result for manager/admin Telegram messages.

## Workflow

1. Build the expected artifact manifest from the selected flow:
   - local PDF
   - local Excel/workbook output when applicable
   - drawing artifact when manager provided one
   - Sheets row/update
   - YouGile card
   - YouGile PDF upload
   - YouGile drawing upload when a drawing exists
   - operation_log stages.
2. Check required local files exist and are non-empty.
3. Verify the PDF opens and its first page renders when PDF output is required
   and a local PDF renderer is available.
4. Check external operation statuses:
   - `completed` is accepted
   - documented `already_exists`/reused stage is accepted
   - missing or failed required stages are not accepted.
5. Confirm optional artifacts are reported as warnings rather than hidden.
6. Confirm the internal QA report includes useful evidence and blockers.
7. Confirm the ordinary manager-facing success report stays business-focused:
   КП, Google Sheets, and YouGile only. Internal `request_id`,
   orchestrator/acceptance wording, selected skills, UUIDs, and debug IDs must
   not appear in ordinary success captions.
8. Confirm manager/admin-visible wording, buttons, images, and report lines did
   not change unless explicitly approved by the user. Product illustration
   images may be used as an initial clarification aid, but repeated follow-up
   clarifications must not resend the same image unless requested.
9. Classify the result:
   - `accepted` when all required checks pass
   - `needs_rework` when retrying code or an operation should fix the issue
   - `blocked` when credentials/access/files/environment prevent completion
   - `manual_required` when a human must inspect or complete an operation.

## Acceptance Criteria

- Every required local artifact exists.
- Required PDF files render successfully when a local renderer is available.
- If the renderer is unavailable, the report includes a visible warning instead
  of silently skipping render QA.
- Drawing-backed requests include drawing selection/source evidence in the
  artifact manifest when available; missing selection evidence is a visible
  warning.
- Drawing-backed requests include Excel placement evidence from the sidecar
  artifact manifest when Excel inserted the drawing. If Excel reports that it
  did not insert the drawing, completion is blocked.
- Excel drawing placement evidence must stay inside the selected anchor and
  preserve drawing aspect ratio; outside-anchor or distorted placement blocks
  completion.
- Excel drawing placement must not overlap declared offer-content forbidden
  zones such as table or important text ranges.
- When PDF rendering and image tooling are available, drawing-backed requests
  must pass a final-PDF visual smoke-check proving the drawing image is visible
  on the rendered offer page.
- Required external operations have `completed` or documented `already_exists`
  status.
- Sheets row/update status is present when the flow requires Sheets.
- YouGile card status is present when the flow requires YouGile.
- YouGile PDF upload status is present when a KPI PDF is required.
- YouGile drawing upload/reference is present when a drawing exists.
- Missing optional artifacts are visible warnings.
- Missing required artifacts or failed required operations block final
  completion.
- Internal QA report includes selected skills, acceptance result, verification
  evidence, warnings, and blockers.
- Ordinary manager/admin-facing success reports do not expose selected skills,
  acceptance result, orchestrator wording, internal `request_id`, UUIDs, or
  debug identifiers.
- Manager/admin-facing wording, images, buttons, and report lines stay stable
  unless the user explicitly approved the visible change.
- Retry after `needs_rework` repairs only the missing artifact/operation and
  reuses completed external stages instead of creating duplicate CRM, Sheets,
  or YouGile records.

## Failure Handling

- Missing required local file: `needs_rework` if regeneration is possible,
  otherwise `blocked`.
- Non-renderable PDF: `needs_rework`.
- Sheets/YouGile failed operation: `needs_rework` if retryable; `blocked` if
  credentials, access, or remote availability prevent action.
- Missing drawing upload when drawing exists: `needs_rework` unless upload is
  impossible due to access, then `blocked`.
- Drawing not visible in the rendered final PDF: `needs_rework`.
- Drawing placement overlapping declared offer content:
  `drawing_overlaps_offer_content`.
- Unverifiable visual content: `manual_required` with exact inspection target.
- Optional artifact missing: warning only, unless the selected skill marks it as
  required.
- User-facing output regression or leaked internal acceptance/debug evidence:
  `needs_rework` until reverted or explicitly approved.

## Verification Commands/Tests

```powershell
python -m pytest tests/test_intake_logic.py
python -m pytest tests/test_excel_service.py
python scripts/pre_deploy_qa.py
```

Use targeted tests for the changed operation stage first. Run the full
pre-deploy gate before final acceptance of shared artifact or retry behavior.

## Notes

- Retry/resume must reuse completed external operations instead of duplicating
  Sheets rows, contacts, YouGile cards, or uploads.
- Operation stages include `contact`, `excel`, `sheets`, `yougile_card`,
  `yougile_pdf`, and `yougile_drawing` where applicable.
- This skill is an acceptance gate; it should run after implementation skills
  such as `offer-drawing-insertion` and `intake-field-extraction`.
