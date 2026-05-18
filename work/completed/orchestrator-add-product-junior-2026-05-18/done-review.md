# Done Review: Add-Product Handoff, Auto-Orchestrator, Local Junior Worker

Date: 2026-05-18

## Result

Status: accepted

Implemented and verified three related but separately committable slices:

1. Add-product candidate handoff:
   - `--add-product` is the preferred candidate-product handoff.
   - Candidate reports render scaffold, checklist, test plan, blockers,
     selected skills, acceptance result, and next commands.
2. Auto-orchestrator:
   - `scripts/auto_orchestrator.py` runs `orchestrator_gate` only when changed
     files touch orchestrator, product, extraction, or product QA surfaces.
3. Local junior worker:
   - `scripts/delegate_junior.py` supports a local Ollama junior provider.
   - `dry-run` is the committed default; `suggest` is the recommended mode for
     reviewed local junior patches.
   - Patch safety checks run before any apply.

Project knowledge and request-flow docs were updated with the new operating
rules.

## Verification

- `python -m pytest --basetemp=tests_artifacts/integration-final tests/test_quality_gates.py tests/test_product_orchestrator.py tests/test_add_product_scaffold.py tests/test_junior_delegate.py -q` -> 56 passed
- `python scripts/product_orchestrator.py --add-product tests_artifacts/add-product-live-smoke-utf/candidate.json --calculators-dir tests_artifacts/add-product-live-smoke-utf` -> ready / accepted
- `python scripts/auto_orchestrator.py --changed-file scripts/product_orchestrator.py --list` -> orchestrator gate ran and passed
- `python scripts/orchestrator_gate.py` -> 9 passed
- `python scripts/skill_contract_qa.py` -> passed
- `python -m pytest --basetemp=tests_artifacts/final-quality tests/test_quality_gates.py tests/test_product_orchestrator.py tests/test_add_product_scaffold.py tests/test_junior_delegate.py tests/test_bootstrap.py::test_env_example_lists_required_settings -q` -> 57 passed
- `python scripts/pre_deploy_qa.py` -> 345 passed

## Notes

- Local `.env` had mojibake paths for `CALCULATORS_DIR` and `DATA_DIR`; both
  were corrected locally to relative paths (`calculators`, `data`). `.env` is
  gitignored and must not be committed.
- Local Ollama `qwen2.5:7b` is slow on this notebook and should only be used
  for tiny junior tasks in `suggest` mode.
- A DeepSeek provider was prototyped during the phase, then removed from
  committed code to preserve the project's closed-loop/local-only constraint.
- Junior delegation is local-only in committed project code. Cloud LLM
  providers must not be added without explicitly revisiting the closed-loop
  project rule.
