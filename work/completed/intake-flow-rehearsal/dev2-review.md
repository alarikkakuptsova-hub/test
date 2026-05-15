# Review Patch: developer 2 → integrated intake-flow-rehearsal

**Mode:** review of the already-integrated, green implementation. No fork, no
file overwrites. Proposed changes only — apply after agreement.

**Reviewed files (dev 2 deliverables):** `work/intake-flow-rehearsal/code-research.md`,
`.claude/skills/intake-flow-rehearsal/SKILL.md`, `.claude/skills/INDEX.md`,
`tests/_intake_harness/pdf.py`, `tests/_intake_harness/excel.py`.

**Verdict:** the integrated version is correct and complete — `intake_flow_rehearsal.py`
runs 5/5, scenario assertions are sound, citations in `code-research.md` check
out. Keep it. Two point-improvements are worth applying; the rest is optional
or out of scope. Nothing below is a bug fix — none of these block deploy.

---

## P1 — `code-research.md`: record the visual-threshold value (recommended)

**What.** In the answer about PDF/drawing checks, add the actual threshold:
`_image_contains_thumbnail` accepts a match when the mean per-channel
`ImageChops.difference` score is `<= 18.0` — a hard-coded literal at
`bot/handlers/intake.py:1385`, with no named constant.

Suggested addition to Q8 (or a new line in "Harness Implications"):

> The drawing visual check passes when the mean per-channel image-difference
> score is `<= 18.0` (`bot/handlers/intake.py:1385`). This is an unnamed
> literal; `tests/_intake_harness/pdf.py` must mirror it and stay in sync if
> the production value changes.

**Why better.** The tech-spec Task 1 explicitly listed "visual threshold" as a
research target. The current doc cites the matcher function
(`bot/handlers/intake.py:1335`) but never states the value, so whoever tunes
the with-drawing fixture has to re-derive it from source. One line closes that.

**Tests.** Doc-only change — no code tests. Optionally `python scripts/pre_deploy_qa.py`
to confirm the `docs_freshness` gate still passes.

---

## P2 — `excel.py`: remove dead code (recommended)

**What.** `tests/_intake_harness/excel.py` defines `FakeExcelExport` (lines
~23-64) and `make_fake_fill_and_export` (lines ~66-67). Nothing imports them:
`scenarios.py` imports only `fake_excel_export`, and `services.py`
`IntakeServicePatches._fill_and_export` implements the retry/cancel behaviour
itself (`fail_first_excel_without_pdf`, `cancel_after_excel`). After removal,
the now-unused imports `from collections.abc import Callable` and
`from dataclasses import dataclass, field` should also be dropped.

Keep `DEFAULT_DRAWING_PLACEMENT`, `write_excel_artifact_manifest`, and
`fake_excel_export` — those are on the live path.

**Why better.** ~45 lines of unreachable code (YAGNI). `FakeExcelExport`
duplicates the retry logic that already lives in `IntakeServicePatches`, so it
is a second source of truth that can silently drift. Removing it is lower risk
than keeping it.

**Tests.**
```powershell
python scripts/intake_flow_rehearsal.py        # expect 5/5 PASS
pytest tests/test_intake_logic.py tests/test_e2e_intake_flow.py
python scripts/pre_deploy_qa.py
```

---

## P3 — `code-research.md`: `already_exists` is never written (optional, accuracy)

**What.** Q6 says `_accept_order_artifacts` requires "completed/already-existing
operation stages". Accurate about what acceptance *accepts*
(`{"completed", "already_exists"}`, `intake.py:1133`), but the intake path
never writes `already_exists` — step reuse is logged as `skipped`
(`_run_step`, `intake.py:1657-1663`). The original first-pass `completed` row
is what keeps acceptance green on retry.

**Why better.** Prevents a future reader from grepping for an `already_exists`
row that never appears. One clarifying clause.

**Tests.** Doc-only.

---

## P4 — `pdf.py`: document the page-geometry coupling (optional)

**What.** `write_pdf_with_drawing` hard-codes a 420×300 page and a comment with
the candidate-grid arithmetic (`300 * 0.42 = 126`, stride 31) so the embedded
image lands exactly on a matcher grid point. It works and the rehearsal is
green, so **do not change the code** — but the coupling is invisible: change
the page size or the drawing aspect ratio and the visual check silently fails.

Proposed: keep the implementation, expand the comment to state the invariant
explicitly ("page height, drawing ratio, and embed rect are tuned together so
an all-interior crop lands on the stride grid; changing any one requires
re-checking the others against `_image_contains_thumbnail`").

**Why better.** Makes the fragile-by-design fixture safe to maintain.

**Tests.** Comment-only — `python scripts/intake_flow_rehearsal.py` to confirm
the with-drawing scenario stays green if the comment edit is bundled with any
fixture tweak.

---

## P5 — Side observation, not a dev-2 deliverable: dead code in `bot_session.py`

`tests/_intake_harness/bot_session.py` `TelegramRecorder` and `FakeMessage` are
currently unused — `scenarios.py` imports only `DummyState`. Because the
integrated scenarios drive `continue_after_params` directly (no real Dispatcher,
no `dp.feed_update`, no outbound Telegram calls), the Telegram recorder is never
exercised. This is developer 1's file — flagging only so the owner decides:
remove it, or wire it in if a future scenario feeds real updates.

---

## Not proposed

- **SKILL.md** — accurate and template-compliant; the scenario contract already
  conveys "completed + accepted". No change.
- **INDEX.md** — the `intake-flow-rehearsal` card is present, well-formed, and
  matches the index format. No change.
- **pdf.py / excel.py behaviour** — green; no functional change proposed.
- The "real Dispatcher + `feed_update`" path from the tech-spec Data Flow is not
  used; `scenarios.py` calls `continue_after_params` directly with `DummyState`.
  SKILL.md already allows "direct public intake entry points", so this is a
  conscious, documented deviation — left as-is.

## Suggested decision

Apply **P1** and **P2** (low risk, real value). Treat **P3/P4** as optional
polish. Route **P5** to developer 1. Re-run `python scripts/intake_flow_rehearsal.py`
and `python scripts/pre_deploy_qa.py` after P2; both should stay green.
