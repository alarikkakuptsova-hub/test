---
name: intake-field-extraction
description: Use when manager messages must be parsed into validated order fields, including delivery city recognition and confirmation policy.
---

# Intake Field Extraction

## Short Description

Owns extraction, normalization, validation, and confirmation policy for order
fields from manager messages. Delivery city recognition belongs here; repeated
city prompts on normal requests are extraction gaps.

## When To Use

- Manager text or voice transcript must be converted into order fields.
- Delivery city is missing, ambiguous, repeatedly re-asked, or normalized
  incorrectly.
- Object name, client/company name, desired delivery date, quantity, or
  product-specific required params need extraction rules.
- LLM-filled critical fields need confirmation markers.
- New manager wording should become deterministic tests or fixtures.
- Intake behavior must distinguish desired delivery date from next-contact
  planning date.

## Inputs

- Manager message text or voice transcript.
- Combined intake buffer for forwarded/client fragments from the same manager.
- Product context from `ProductConfig`.
- Existing deterministic extraction patterns and city aliases.
- Product required params and `critical_fields`.
- Existing fixtures in `bot/products/fixtures.py`.
- Regression targets in `tests/test_llm_mapping.py` and
  `tests/test_intake_logic.py`.

## Outputs

- Extracted common fields:
  - `object_name`
  - `client_name`
  - `client_phone`
  - `quantity`
  - `delivery_date`
  - `delivery_city`
- Extracted product-specific `params`.
- `ExtractedField` source/reason/validated metadata for policy decisions.
- Focused clarification question when a required field cannot be determined.
- Updated tests/fixtures/skill notes for new successful wording patterns.
- Acceptance result: `accepted`, `needs_rework`, `blocked`, or
  `manual_required`.

## Workflow

1. Read the current project extraction policy in
   `.claude/skills/project-knowledge/references/patterns.md`.
2. Identify the field gap and whether it is deterministic, LLM-only,
   ambiguous, or a product contract issue.
3. Prefer deterministic extraction before LLM for known formats, city aliases,
   dates, quantities, and product params.
4. For delivery city:
   - detect city from the first manager message whenever possible
   - normalize known spellings and variants
   - distinguish city from object name, client address, and planning text
   - ask one focused clarification only when the city cannot be determined
   - treat repeated city prompts on normal requests as `needs_rework`.
5. For critical fields:
   - reject ambiguous/conflicting/invalid values into `missing`
   - mark validated LLM-filled critical fields for manager confirmation
   - accept deterministic validated fields silently.
6. Add or update focused tests before changing extraction behavior when the
   current gap is reproducible.
7. Update fixtures or skill notes when a successful real manager wording becomes
   reusable.
8. Run targeted tests and classify the acceptance result.

## Acceptance Criteria

- Delivery city is extracted and normalized or explicitly requested before
  Excel, Sheets, YouGile, or calculator work starts.
- A normal manager request must not repeatedly ask for delivery city; that is a
  skill failure and requires rework.
- Object name, client/company name, delivery date, quantity, and
  product-required params are either validated or re-asked.
- Desired delivery date is not confused with next-contact planning date.
- LLM values for critical fields are marked for manager confirmation.
- Known city/client/date/quantity patterns have deterministic regression tests.
- New extraction rules are covered in `tests/test_llm_mapping.py` and/or
  `tests/test_intake_logic.py`.
- Deterministic values are not overwritten by LLM output.

## Failure Handling

- Missing or ambiguous delivery city after normal wording: `needs_rework` with a
  test fixture for the wording.
- Truly absent delivery city: ask one focused clarification and keep the flow
  blocked before external writes until answered.
- Conflicting field values: re-ask the field and mark the extracted value as not
  validated.
- Product cannot be identified: store collected text and let the manager choose
  product, then re-run extraction with forced product context.
- Missing product contract facts or fixture examples: `blocked` until the
  product contract is clarified.
- LLM timeout or malformed JSON: continue with deterministic extraction when
  enough fields are validated; otherwise ask focused clarifications.

## Verification Commands/Tests

```powershell
python -m pytest tests/test_llm_mapping.py
python -m pytest tests/test_intake_logic.py
python scripts/llm_quality.py
python scripts/pre_deploy_qa.py
```

Run the smallest targeted tests first. Run `llm_quality` when extraction
behavior or fixtures change, and `pre_deploy_qa` before final acceptance of a
shared intake change.

## Notes

- Common business fields are dedicated FSM keys, not product params:
  `object_name`, `client_name`, `client_phone`, `quantity`, `delivery_date`,
  and `delivery_city`.
- `extract_params()` returns `extracted_fields` metadata; callers outside the
  extraction pipeline do not need to consume it directly.
- City recognition must improve through deterministic patterns and regression
  tests, not through a steady-state policy of repeatedly asking managers.
- Delivery-context phrases such as `Доставка Хабаровск`, `Поставка на объект во
  Владивосток`, and `Отгрузка до Артема` are deterministic delivery-city
  signals.
- City names inside object names, such as `ЖК Владивосток`, are not delivery
  cities unless delivery context is present.
