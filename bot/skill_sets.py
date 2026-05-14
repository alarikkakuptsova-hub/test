from __future__ import annotations

PRODUCT_ORCHESTRATION_SKILLS = (
    "project-knowledge",
    "product-add-orchestrator",
    "intake-field-extraction",
)

RUNTIME_ACCEPTANCE_SKILLS = (
    "intake-field-extraction",
    "offer-drawing-insertion",
    "artifact-acceptance-qa",
)

ORDER_OWNER_SKILLS = (
    *PRODUCT_ORCHESTRATION_SKILLS,
    *tuple(skill for skill in RUNTIME_ACCEPTANCE_SKILLS if skill not in PRODUCT_ORCHESTRATION_SKILLS),
)
