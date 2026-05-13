---
name: offer-drawing-insertion
description: Use when a commercial offer must include or verify a manager-provided drawing, image, or selected PDF page.
---

# Offer Drawing Insertion

## Short Description

Owns insertion and acceptance of manager-provided drawings in commercial
offers. The skill covers selection handoff, Excel placement, PDF export
visibility, and YouGile drawing references.

## When To Use

- A manager says a drawing exists for an order.
- A request includes an image, drawing file, or multi-page PDF.
- Excel offer generation must place a drawing into a calculator workbook.
- A final PDF must prove the drawing is visible and not distorted.
- YouGile must reference or upload the drawing.

## Inputs

- Manager-provided image/PDF drawing files.
- Drawing-selector output: selected image or PDF page, confidence, and fallback
  notes.
- Product type and calculator workbook.
- Excel drawing anchor:
  - named range `МЕСТО_ЧЕРТЕЖА`
  - visible placeholder text `место для чертежа`
  - product fallback area for balcony and smoke-passage offers.
- Generated offer PDF path.
- YouGile card/upload operation results.

## Outputs

- Workbook and PDF where the drawing is visible when one was provided.
- YouGile drawing reference or upload result when a drawing exists.
- Acceptance result: `accepted`, `needs_rework`, `blocked`, or
  `manual_required`.
- Notes for any fallback path used.

## Workflow

1. Confirm whether a drawing exists before external writes.
2. If the drawing is a multi-page PDF or ambiguous image set, use
   `.claude/agents/drawing-selector/AGENT.md` to choose the relevant page/image.
3. Insert the selected drawing into Excel:
   - prefer named range `МЕСТО_ЧЕРТЕЖА`
   - fall back to visible placeholder text `место для чертежа`
   - for balcony and smoke-passage workbooks, use the right-side offer fallback
     area when no named range or placeholder exists.
4. Preserve aspect ratio, center the drawing, and keep padding inside the anchor
   area.
5. Export the offer PDF.
6. Verify the PDF renders and the drawing is visible.
7. Attach or reference the drawing in YouGile when a drawing exists.
8. Classify the result:
   - `accepted` when every acceptance criterion passes
   - `needs_rework` when placement/export/upload can be retried in code
   - `blocked` when required files or workbook structure are unavailable
   - `manual_required` when page selection or visual inspection cannot be
     automated confidently.

## Acceptance Criteria

- PDF exists and renders.
- Drawing is present in the final PDF when the manager provided one.
- When render/image tooling is available, the final PDF visual smoke-check can
  find the inserted drawing on the rendered offer page.
- Drawing is not visibly stretched; original aspect ratio is preserved.
- Drawing is centered within the selected anchor/fallback area.
- Drawing does not cover the offer table, totals, client data, or important
  text.
- Declared forbidden zones from the Excel sidecar manifest do not intersect
  with the drawing placement.
- YouGile receives the drawing reference/upload when a drawing exists.
- If insertion cannot be completed or verified, the result is
  `blocked`/`manual_required`, not `accepted`.

## Failure Handling

- Missing drawing file after manager said one exists: `blocked`.
- Ambiguous PDF page without a vision-capable model or confident selection:
  `manual_required`.
- No named range, no placeholder, and no product fallback area:
  `needs_rework` for workbook support unless the offer can validly proceed with
  YouGile-only drawing reference and the limitation is reported.
- PDF export failure or non-renderable PDF: `needs_rework` or `blocked`
  depending on the root cause.
- YouGile drawing upload failure after local PDF success: `needs_rework` unless
  credentials/access are missing, then `blocked`.

## Verification Commands/Tests

```powershell
pytest tests/test_excel_service.py
pytest tests/test_intake_logic.py
python scripts/pre_deploy_qa.py
```

Use targeted tests first when changing drawing placement. Run the full
pre-deploy gate before final acceptance when the implementation surface affects
the commercial offer flow.

## Notes

- Existing drawing placement patterns are documented in
  `.claude/skills/project-knowledge/references/patterns.md`.
- The drawing selector is a handoff contract, not a substitute for final PDF
  acceptance.
- Direct visible YouGile raw file URLs should not be shown to managers; use
  clickable filenames in card text.
