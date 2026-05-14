# Orchestrator Skills Closure - 2026-05-14

## Status

Implemented and locally verified. Commit is intentionally not created yet
because committing requires explicit user approval.

## Summary

Built the orchestrator skill architecture and runtime acceptance layer so the
bot does not mark a production order complete until selected skills and
artifact checks pass. The work covers skill discovery, product/add-product
handoffs, intake extraction, drawing insertion, artifact acceptance, retry
loops, processing cancellation, Faraday research handoff, and `/done` closure
rules.

## Selected Skills And Agents

- `project-knowledge`
- `product-add-orchestrator`
- `intake-field-extraction`
- `offer-drawing-insertion`
- `artifact-acceptance-qa`
- `drawing-selector`
- `llm-quality`
- `product-alias-researcher`
- `Faraday` as an allowed alias/product wording handoff
- `documentation-reviewer` and `completeness-validator` through `/done`

## Acceptance Result

`accepted` for local automated gates.

Remaining manual/live checks:

- Run one real Telegram flow without a drawing.
- Run one real Telegram flow with a drawing and inspect the final КП.
- Try cancellation while a request is processing.
- Decide whether to commit as one change or split into smaller logical commits.

## Verification

- `python scripts/skill_contract_qa.py` passed.
- `python -m pytest tests/test_product_orchestrator.py tests/test_skill_contracts.py` passed.
- `python -m pytest tests/test_excel_service.py tests/test_intake_logic.py tests/test_e2e_intake_flow.py` passed.
- `python scripts/pre_deploy_qa.py` passed with `311 passed`.
- `git diff --check` passed; only CRLF warnings were reported.

Known non-blocking warning:

- pytest cache cannot write `.pytest_cache` on this Windows workspace
  (`WinError 183` / permission warning). Tests still pass.

## Notes

Runtime order completion now checks local PDF evidence, operation-log stages,
Sheets/YouGile evidence, drawing upload requirements, PDF renderability,
drawing visual smoke-checks, Excel drawing placement sidecar evidence, anchor
bounds, aspect ratio, and declared forbidden-zone overlap.

The product/add-product side now requires an `alias_research` handoff and
accepts either `product-alias-researcher` or `Faraday` as the researcher. The
orchestrator remains the acceptance owner and must not let research handoffs
edit code or approve business rules.
