# add-product

Orchestrates adding a new product without scattering manual edits across the
codebase.

## Command Shape

`/add-product <display name>`

## Inputs To Collect

Interview the requester and collect:

- stable ASCII `product_id`
- canonical Russian `display_name`
- aliases and historical names
- required intake params
- Excel param cells and delivery-city cell
- default params, if any
- critical fields beyond `delivery_date` and `client_name`, if any
- YouGile operational column
- local calculator filename
- YouGile calculator-card title aliases
- sample manager requests for LLM fixtures

## Workflow

1. Validate completeness of the interview answers.
2. Add one `ProductConfig` in `bot/products/registry.py`.
3. Add or update deterministic extraction fixtures so every
   `required_params` item is covered.
4. Run registry contract tests:

   ```powershell
   python scripts/llm_quality.py
   ```

5. Run full QA:

   ```powershell
   python scripts/pre_deploy_qa.py
   ```

6. Update project knowledge:
   - `.claude/skills/project-knowledge/references/product-rules.md`
   - `.claude/skills/project-knowledge/references/architecture.md`, if the
     product changes shared routing or external operations
   - `.claude/skills/project-knowledge/references/patterns.md`, if the product
     introduces a reusable implementation pattern

## Scaffold Rules

- Product metadata belongs only in `bot/products/registry.py`.
- Do not add product-specific constants to `llm.py`, `excel.py`, or
  `yougile.py`.
- If the new product needs new extraction vocabulary, add it to the shared
  deterministic extraction layer with tests.
- If the product has business routing rules, keep those rules explicit in
  `intake.py` until the full FSM-from-config work moves routing into config.

## Output

Return:

- changed files
- new `product_id`
- tests run and result
- unresolved business questions, if any
- docs sections updated
