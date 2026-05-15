# Code Research: intake-flow-rehearsal

## Questions And Answers

1. What public construction point can the rehearsal use?

   `bot/main.py` exposes `create_dispatcher()` and returns an aiogram
   `Dispatcher` with `MemoryStorage`, middleware, and all routers registered.
   The intake router is included directly, so no new production hook is needed
   for dispatcher-level rehearsal (`bot/main.py:22`, `bot/main.py:23`,
   `bot/main.py:27`).

2. What in-process intake entry points already exist?

   `start_intake_flow()` accepts manager text plus FSM state and supports a
   `dry_run` flag (`bot/handlers/intake.py:695`, `bot/handlers/intake.py:701`).
   `continue_after_params()` is the main public continuation point after params
   are collected (`bot/handlers/intake.py:821`).

3. What return shape should completed and failed scenarios assert?

   A successful non-dry flow returns `status: completed`, `request_id`,
   `pdf_path`, Sheets row, YouGile identifiers, selected skills,
   `acceptance_result`, artifact manifest, and warnings
   (`bot/handlers/intake.py:1058`, `bot/handlers/intake.py:1067`).
   Artifact acceptance failure returns `status: error`,
   `error_type: artifact_acceptance`, `acceptance_result`, blockers, and
   warnings (`bot/handlers/intake.py:1024`, `bot/handlers/intake.py:1033`,
   `bot/handlers/intake.py:1039`). Step exceptions return `status: error`,
   `error_type`, `request_id`, and `retry_action`
   (`bot/handlers/intake.py:1691`, `bot/handlers/intake.py:1695`).

4. How should requests, drafts, and operation logs be inspected?

   The DB has `requests`, `request_drafts`, and append-only `operation_log`
   tables (`bot/db.py:31`, `bot/db.py:53`, `bot/db.py:66`). Test/rehearsal code
   can use in-memory SQLite via `db.init_memory()` (`bot/db.py:97`), inspect
   requests with `get_request()` (`bot/db.py:183`), inspect drafts with
   `get_request_draft()` (`bot/db.py:244`), and inspect operations with
   `get_operation_log()` (`bot/db.py:347`).

5. What is the dry-run boundary?

   `continue_after_params()` saves the draft, then if `dry_run` is true marks
   the request and draft completed and returns `dry_run_completed` before Excel,
   Sheets, contacts, or YouGile are called (`bot/handlers/intake.py:839`,
   `bot/handlers/intake.py:848`, `bot/handlers/intake.py:853`). Existing tests
   assert external calls are not reached and `operation_log` remains empty
   (`tests/test_intake_logic.py:2110`, `tests/test_intake_logic.py:2127`,
   `tests/test_intake_logic.py:2134`, `tests/test_intake_logic.py:2136`).

6. What real artifact acceptance does the rehearsal need to satisfy?

   `_accept_order_artifacts()` requires local PDF existence, a Sheets row, a
   YouGile task id, a YouGile PDF URL, and completed/already-existing operation
   stages (`bot/handlers/intake.py:1091`, `bot/handlers/intake.py:1101`,
   `bot/handlers/intake.py:1103`, `bot/handlers/intake.py:1105`,
   `bot/handlers/intake.py:1130`, `bot/handlers/intake.py:1135`). It returns
   `accepted` only when no blockers are present (`bot/handlers/intake.py:1153`,
   `bot/handlers/intake.py:1155`). Acceptance recognizes `already_exists`
   rows, but the current retry path writes `skipped` for reused stages; the
   original `completed` row is what keeps retry acceptance green
   (`bot/handlers/intake.py:1657`, `bot/handlers/intake.py:1660`).

7. How are PDF rendering and missing PyMuPDF handled?

   PDF QA uses `drawing_selector.fitz.open()`, loads the first page, and renders
   a pixmap (`bot/handlers/intake.py:1241`, `bot/handlers/intake.py:1249`,
   `bot/handlers/intake.py:1257`). If `fitz` is unavailable, runtime acceptance
   reports the blocker `pdf_render_unavailable:PyMuPDF`
   (`bot/handlers/intake.py:1242`, `bot/handlers/intake.py:1244`). The rehearsal
   harness should hard-fail on missing PyMuPDF rather than skip because the
   feature spec requires real PDF creation/rendering.

8. What drawing-specific evidence is expected?

   Drawing flows add `yougile_drawing` to required operation stages
   (`bot/handlers/intake.py:1083`, `bot/handlers/intake.py:1086`), run a visual
   check against the rendered PDF (`bot/handlers/intake.py:1111`,
   `bot/handlers/intake.py:1291`, `bot/handlers/intake.py:1335`), and read Excel
   placement evidence from the sidecar manifest (`bot/handlers/intake.py:1119`,
   `bot/handlers/intake.py:1121`). Missing drawing selection is a warning, not a
   blocker (`bot/handlers/intake.py:1109`). The visual check passes when the
   mean per-channel image-difference score is `<= 18.0`, an unnamed literal at
   `bot/handlers/intake.py:1385`; PDF/drawing harness fixtures must satisfy this
   threshold and stay in sync if the production value changes.

9. What retry/idempotency mechanism exists?

   `_run_step()` checks `get_latest_completed_operation()` before calling the
   external function and logs a `skipped` operation when a completed step can be
   reused (`bot/handlers/intake.py:1646`, `bot/handlers/intake.py:1657`,
   `bot/handlers/intake.py:1660`). Excel can only be reused if the expected PDF
   path exists (`bot/handlers/intake.py:1746`, `bot/handlers/intake.py:1749`).
   Tests show retry after YouGile failure reuses contact/excel/sheets/card and
   retries only PDF upload (`tests/test_intake_logic.py:1574`,
   `tests/test_intake_logic.py:1581`, `tests/test_intake_logic.py:1588`), while
   retry after a missing-PDF acceptance gap regenerates Excel/PDF and skips
   completed downstream stages (`tests/test_intake_logic.py:1695`,
   `tests/test_intake_logic.py:1705`, `tests/test_intake_logic.py:1712`).

10. What cancellation hook exists for processing-time cancel?

    `cancel_flow()` updates the request to `cancelled_manual`, marks the draft
    cancelled, clears state, and returns `cancelled_manual`
    (`bot/handlers/intake.py:1612`, `bot/handlers/intake.py:1618`,
    `bot/handlers/intake.py:1621`). `continue_after_params()` calls
    `_stop_if_cancelled()` between external stages (`bot/handlers/intake.py:899`,
    `bot/handlers/intake.py:923`, `bot/handlers/intake.py:941`,
    `bot/handlers/intake.py:976`, `bot/handlers/intake.py:1012`), so the
    rehearsal should inject cancellation through service fakes rather than add
    production-only hooks.

## Harness Implications

- PDF helpers must import real `fitz` and raise a clear blocker when it is
  missing, because runtime acceptance treats missing PyMuPDF as a red result.
- Excel helpers should fake `excel.fill_and_export()` by creating the expected
  output PDF and, when a drawing exists, writing
  `<offer>.artifacts.json` with a `drawing_excel_placement` payload matching
  `excel._write_artifact_manifest()` (`bot/services/excel.py:139`,
  `bot/services/excel.py:140`, `bot/services/excel.py:574`,
  `bot/services/excel.py:578`).
- Scenario assertions should use return dictionaries, SQLite request/draft
  status, operation-log rows, service recorder call counts, and disk artifacts.
  They should not depend on Telegram Russian UX copy.
