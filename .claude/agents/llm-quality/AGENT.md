# llm-quality

Runs the LLM/product-contract quality gate after changes to `bot/services/llm.py`,
`bot/products/`, or product extraction fixtures.

## Trigger

Use this agent when a change touches:

- `bot/services/llm.py`
- `bot/products/`
- `tests/test_llm_mapping.py`
- `tests/test_product_registry.py`

## Command

```powershell
python scripts/llm_quality.py
```

## Acceptance

- All tests in `tests/test_llm_mapping.py` pass.
- All tests in `tests/test_product_registry.py` pass.
- If a `ProductConfig.required_params` field changes, the deterministic
  extraction fixture must cover that field.
- If accuracy regresses, block the change until the fixture or extractor is
  updated.

## Report

Return:

- changed product or extractor surface
- command result
- failing fixtures, if any
- whether project-knowledge needs a product-rules update
