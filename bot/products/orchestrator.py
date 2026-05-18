from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from bot.products import registry
from bot.products.fixtures import build_product_intake_fixtures
from bot.services import llm
from bot.skill_sets import PRODUCT_ORCHESTRATION_SKILLS
from scripts import add_product_scaffold
from scripts import skill_contract_qa


TEST_PRODUCT_ID = "ac_boxes"
AcceptanceResult = Literal["needs_rework", "blocked", "manual_required", "accepted"]
INTERVIEW_BLOCKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "1. Идентичность продукта",
        (
            "Какое каноническое название продукта показываем менеджеру?",
            "Какой стабильный ASCII product_id используем в коде?",
            "Какие aliases и исторические названия должен понимать бот?",
        ),
    ),
    (
        "2. Параметры заявки",
        (
            "Какие параметры обязательны для расчета?",
            "Какие параметры необязательны или имеют defaults?",
            "Какие поля считаем критичными и перепроверяем, если их дал LLM?",
        ),
    ),
    (
        "3. Excel-калькулятор",
        (
            "Как называется файл калькулятора в calculators/?",
            "В какие листы и ячейки пишем каждый параметр?",
            "В какую ячейку пишем город поставки?",
            "Есть ли варианты калькулятора и правило выбора варианта?",
        ),
    ),
    (
        "4. FSM и бизнес-логика",
        (
            "Нужно ли копировать общее количество в параметр калькулятора?",
            "Нужно ли нормализовать длину/размеры в мм?",
            "Есть ли routing rules, которые меняют продукт или калькулятор?",
            "Нужно ли показывать менеджеру экран подтверждения defaults?",
        ),
    ),
    (
        "5. YouGile и внешние системы",
        (
            "В какую YouGile-колонку попадает продукт?",
            "Какие названия карточек калькуляторов считаем валидными?",
            "Есть ли особенности файлов КП/чертежей для этого продукта?",
        ),
    ),
    (
        "6. Примеры для распознавания",
        (
            "Дай 3-5 реальных фраз менеджера для этого продукта.",
            "Какие слова менеджеры используют вместо канонического названия?",
            "Какие параметры чаще всего пишут неформально?",
        ),
    ),
    (
        "7. Проверка готовности",
        (
            "Какой минимальный dry-run должен дойти до подтверждения заявки?",
            "Какие реальные проверки нужно сделать вручную после QA?",
            "Какие вопросы остаются неподтвержденными и блокируют внедрение?",
        ),
    ),
)


@dataclass(frozen=True)
class OrchestrationCheck:
    name: str
    passed: bool
    detail: str
    failure_result: AcceptanceResult = "blocked"


@dataclass(frozen=True)
class ProductOrchestrationReport:
    product: registry.ProductConfig
    selected_skills: tuple[str, ...]
    checks: tuple[OrchestrationCheck, ...]
    next_commands: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def acceptance_result(self) -> AcceptanceResult:
        return _acceptance_result(self.checks)

    def render(self) -> str:
        status = "ready" if self.ready else "blocked"
        lines = [
            f"Product orchestration: {self.product.product_id} ({self.product.display_name})",
            f"Status: {status}",
            f"Acceptance result: {self.acceptance_result}",
            "Selected skills: " + ", ".join(self.selected_skills),
            "",
            "Checks:",
        ]
        for check in self.checks:
            mark = "OK" if check.passed else "FAIL"
            lines.append(f"- {mark}: {check.name} - {check.detail}")
        lines.append("")
        lines.append("Next commands:")
        lines.extend(f"- {command}" for command in self.next_commands)
        return "\n".join(lines)


@dataclass(frozen=True)
class CandidateProductReport:
    product: registry.ProductConfig | None
    selected_skills: tuple[str, ...]
    checks: tuple[OrchestrationCheck, ...]
    scaffold: str | None
    checklist: str | None
    test_plan: str | None = None
    next_commands: tuple[str, ...] = ()

    @property
    def ready(self) -> bool:
        return self.product is not None and all(check.passed for check in self.checks)

    @property
    def acceptance_result(self) -> AcceptanceResult:
        return _acceptance_result(self.checks)

    @property
    def blockers(self) -> tuple[OrchestrationCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)

    def render(self) -> str:
        product_label = (
            "unknown"
            if self.product is None
            else f"{self.product.product_id} ({self.product.display_name})"
        )
        status = "ready" if self.ready else "blocked"
        lines = [
            f"Product candidate orchestration: {product_label}",
            f"Status: {status}",
            f"Acceptance result: {self.acceptance_result}",
            "Selected skills: " + ", ".join(self.selected_skills),
            "",
            "Checks:",
        ]
        for check in self.checks:
            mark = "OK" if check.passed else "FAIL"
            lines.append(f"- {mark}: {check.name} - {check.detail}")
        if self.scaffold is not None:
            lines.extend(["", "Scaffold:", self.scaffold])
        if self.checklist is not None:
            lines.extend(["", self.checklist])
        if self.test_plan is not None:
            lines.extend(["", self.test_plan])
        blockers = self.blockers
        if blockers:
            lines.extend(["", "Blockers:"])
            for check in blockers:
                lines.append(f"- {check.failure_result}: {check.name} - {check.detail}")
        if self.next_commands:
            lines.extend(["", "Next commands:"])
            lines.extend(f"- {command}" for command in self.next_commands)
        return "\n".join(lines)


def render_product_interview(product_name: str) -> str:
    lines = [
        f"Product onboarding interview: {product_name}",
        "",
        "Goal: collect confirmed facts for ProductConfig before editing code.",
        "Output: answered interview, JSON spec, scaffold result, QA report, unresolved blockers.",
        "",
        "Rules:",
        "- Do not invent product business rules.",
        "- Do not deviate from docs/improvement-roadmap.md without explicit user approval.",
        "- At phase start, review work/backlog.md and classify items as include, leave, or drop.",
        "- Keep Telegram UX, buttons, routers, and scheduled jobs unchanged unless separately approved.",
        "- If an answer is unknown, mark it as BLOCKED instead of guessing.",
        "- product-alias-researcher or Faraday handoff is required for every product.",
        "- Use Faraday when explicitly requested or when external product wording is broad/ambiguous.",
        "- Confirm risky alias terms before putting them into ProductConfig.",
        "- Use the shared color vocabulary for every product; unknown color names need RAL clarification.",
        "- Use drawing-selector for every product attachment; vision Ollama is required for automatic PDF page selection.",
        "",
        "Interview blocks:",
    ]
    for title, questions in INTERVIEW_BLOCKS:
        lines.append("")
        lines.append(title)
        lines.extend(f"- {question}" for question in questions)
    lines.extend([
        "",
        "After interview:",
        "- Run product-alias-researcher or Faraday and save its alias_research handoff into the product spec.",
        "- If drawings are supported, use drawing-selector for image/PDF selection.",
        "- Create JSON spec for scripts/add_product_scaffold.py.",
        "- Run: python scripts/product_orchestrator.py --spec path/to/product.json",
        "- Run: python scripts/llm_quality.py",
        "- Run: python scripts/pre_deploy_qa.py",
    ])
    return "\n".join(lines)


def orchestrate_existing_product(
    product_ref: str = TEST_PRODUCT_ID,
    *,
    calculators_dir: str | Path | None = None,
) -> ProductOrchestrationReport:
    product = resolve_product(product_ref)
    checks = [
        _check_skill_contracts(PRODUCT_ORCHESTRATION_SKILLS),
        _check_registry_contract(product),
        _check_required_param_fixtures(product),
        _check_deterministic_fixture(product),
        _check_calculator_files(product, calculators_dir),
        _check_scaffold_spec_roundtrip(product),
    ]
    return ProductOrchestrationReport(
        product=product,
        selected_skills=PRODUCT_ORCHESTRATION_SKILLS,
        checks=tuple(checks),
        next_commands=(
            "python scripts/llm_quality.py",
            "python scripts/pre_deploy_qa.py",
            f"python scripts/product_orchestrator.py {product.product_id}",
        ),
    )


def orchestrate_product_spec(
    spec_path: str | Path,
    *,
    calculators_dir: str | Path | None = None,
) -> CandidateProductReport:
    try:
        spec = add_product_scaffold._load_json(Path(spec_path))
        product = add_product_scaffold.build_product_config(spec)
    except (add_product_scaffold.ScaffoldError, registry.ProductConfigError) as exc:
        return CandidateProductReport(
            product=None,
            selected_skills=PRODUCT_ORCHESTRATION_SKILLS,
            checks=(OrchestrationCheck("spec build", False, str(exc), "needs_rework"),),
            scaffold=None,
            checklist=None,
            next_commands=(
                "python scripts/add_product_scaffold.py --example",
                f"python scripts/product_orchestrator.py --add-product {spec_path}",
            ),
        )

    missing_examples = add_product_scaffold.missing_param_examples(product)
    checks = [
        _check_skill_contracts(PRODUCT_ORCHESTRATION_SKILLS),
        OrchestrationCheck("spec build", True, "JSON spec builds a ProductConfig"),
        _check_alias_research_handoff(spec, product),
        _check_new_registry_contract(product),
        _check_candidate_param_examples(product, missing_examples),
        _check_calculator_files(product, calculators_dir),
        _check_scaffold_spec_roundtrip(product),
    ]
    return CandidateProductReport(
        product=product,
        selected_skills=PRODUCT_ORCHESTRATION_SKILLS,
        checks=tuple(checks),
        scaffold=add_product_scaffold.render_product_config(product),
        checklist=add_product_scaffold.render_checklist(product, missing_examples),
        test_plan=add_product_scaffold.render_test_plan(product, missing_examples),
        next_commands=(
            "python scripts/llm_quality.py",
            f"python scripts/product_orchestrator.py --spec {spec_path}",
            "python scripts/pre_deploy_qa.py",
        ),
    )


def orchestrate_all_products(
    *,
    calculators_dir: str | Path | None = None,
) -> tuple[ProductOrchestrationReport, ...]:
    return tuple(
        orchestrate_existing_product(product.product_id, calculators_dir=calculators_dir)
        for product in registry.PRODUCTS
    )


def _check_new_registry_contract(product: registry.ProductConfig) -> OrchestrationCheck:
    try:
        add_product_scaffold.validate_new_product(product)
    except registry.ProductConfigError as exc:
        return OrchestrationCheck("registry conflict", False, str(exc))
    return OrchestrationCheck(
        "registry conflict",
        True,
        "product_id, aliases, and historical names do not conflict with registry",
    )


def _check_alias_research_handoff(
    spec: dict[str, Any],
    product: registry.ProductConfig,
) -> OrchestrationCheck:
    handoff = spec.get("alias_research")
    if not isinstance(handoff, dict):
        return OrchestrationCheck(
            "alias research handoff",
            False,
            "missing alias_research from product-alias-researcher",
            "manual_required",
        )
    researcher = handoff.get("researcher")
    if researcher not in {"product-alias-researcher", "Faraday"}:
        return OrchestrationCheck(
            "alias research handoff",
            False,
            "alias_research.researcher must be product-alias-researcher or Faraday",
            "manual_required",
        )
    strong_aliases = _string_list(handoff.get("strong_aliases"))
    selected_aliases = _string_list(handoff.get("selected_aliases"))
    if not strong_aliases:
        return OrchestrationCheck(
            "alias research handoff",
            False,
            "alias_research.strong_aliases is empty",
            "manual_required",
        )
    if not selected_aliases:
        return OrchestrationCheck(
            "alias research handoff",
            False,
            "alias_research.selected_aliases is empty",
            "manual_required",
        )
    missing_from_handoff = [
        alias for alias in product.aliases if _normalize(alias) not in {_normalize(item) for item in selected_aliases}
    ]
    if missing_from_handoff:
        return OrchestrationCheck(
            "alias research handoff",
            False,
            "ProductConfig aliases are not confirmed by alias_research.selected_aliases: "
            + ", ".join(missing_from_handoff),
            "manual_required",
        )
    return OrchestrationCheck(
        "alias research handoff",
        True,
        f"aliases are backed by {researcher} handoff",
    )


def _check_candidate_param_examples(
    product: registry.ProductConfig,
    missing_examples: list[str],
) -> OrchestrationCheck:
    if missing_examples:
        return OrchestrationCheck(
            "fixture examples",
            False,
            "missing PARAM_EXAMPLES for: " + ", ".join(missing_examples),
            "needs_rework",
        )
    return OrchestrationCheck(
        "fixture examples",
        True,
        "all required params already have generated fixture examples",
    )


def render_reports_summary(reports: tuple[ProductOrchestrationReport, ...]) -> str:
    ready_count = sum(1 for report in reports if report.ready)
    lines = [
        "Product orchestration batch",
        f"Status: {ready_count}/{len(reports)} ready",
        "",
        "Products:",
    ]
    for report in reports:
        status = "ready" if report.ready else "blocked"
        lines.append(f"- {report.product.product_id}: {status} ({report.acceptance_result})")
        if not report.ready:
            for check in report.checks:
                if not check.passed:
                    lines.append(f"  - {check.name}: {check.detail}")
    lines.append("")
    lines.append("Next commands:")
    lines.append("- python scripts/llm_quality.py")
    lines.append("- python scripts/pre_deploy_qa.py")
    return "\n".join(lines)


def resolve_product(product_ref: str) -> registry.ProductConfig:
    try:
        return registry.get_product(product_ref)
    except KeyError:
        normalized = _normalize(product_ref)
        for product in registry.PRODUCTS:
            if normalized in {_normalize(product.display_name), *(_normalize(alias) for alias in product.aliases)}:
                return product
    raise KeyError(product_ref)


def product_to_spec(product: registry.ProductConfig) -> dict[str, Any]:
    length_routing = None
    if product.length_routing is not None:
        length_routing = {
            "param_name": product.length_routing.param_name,
            "threshold_mm": product.length_routing.threshold_mm,
            "target_product_id": product.length_routing.target_product_id,
        }
    return {
        "product_id": product.product_id,
        "display_name": product.display_name,
        "version": product.version,
        "aliases": list(product.aliases),
        "historical_names": list(product.historical_names),
        "required_params": list(product.required_params),
        "param_map": {key: list(value) for key, value in product.param_map.items()},
        "delivery_city_cell": list(product.delivery_city_cell),
        "yougile_column": product.yougile_column,
        "calculator_file": product.calculator_file,
        "calculator_titles": list(product.calculator_titles),
        "calculator_variants": dict(product.calculator_variants),
        "defaults": dict(product.defaults),
        "critical_fields": sorted(product.critical_fields),
        "quantity_param": product.quantity_param,
        "normalize_length_param": product.normalize_length_param,
        "length_routing": length_routing,
        "defaults_confirmation_fields": list(product.defaults_confirmation_fields),
    }


def _check_registry_contract(product: registry.ProductConfig) -> OrchestrationCheck:
    try:
        registry.validate_registry(registry.PRODUCTS)
    except registry.ProductConfigError as exc:
        return OrchestrationCheck("registry contract", False, str(exc))
    return OrchestrationCheck(
        "registry contract",
        True,
        f"{product.product_id} is part of the validated ProductConfig registry",
    )


def _check_required_param_fixtures(product: registry.ProductConfig) -> OrchestrationCheck:
    try:
        fixtures = build_product_intake_fixtures()
    except registry.ProductConfigError as exc:
        return OrchestrationCheck("generated fixtures", False, str(exc))
    if not any(fixture.product.product_id == product.product_id for fixture in fixtures):
        return OrchestrationCheck(
            "generated fixtures",
            False,
            "no generated intake fixture for this product",
            "needs_rework",
        )
    return OrchestrationCheck(
        "generated fixtures",
        True,
        "required params have generated intake examples",
    )


def _check_deterministic_fixture(product: registry.ProductConfig) -> OrchestrationCheck:
    fixture = next(
        item for item in build_product_intake_fixtures() if item.product.product_id == product.product_id
    )
    fields = llm.deterministic_extract(fixture.text, product.display_name)
    missing = [
        param_name
        for param_name in product.required_params
        if not fields.get(f"params.{param_name}") or not fields[f"params.{param_name}"].validated
    ]
    if missing:
        return OrchestrationCheck(
            "deterministic extraction",
            False,
            f"fixture does not pre-extract required params: {', '.join(missing)}",
            "needs_rework",
        )
    return OrchestrationCheck(
        "deterministic extraction",
        True,
        "generated fixture reaches required params without Ollama",
    )


def _check_calculator_files(
    product: registry.ProductConfig,
    calculators_dir: str | Path | None,
) -> OrchestrationCheck:
    if calculators_dir is None:
        return OrchestrationCheck(
            "calculator files",
            True,
            "skipped file existence check because calculators_dir was not provided",
        )

    root = Path(calculators_dir)
    expected = _unique_calculator_files(product)
    missing = [filename for filename in expected if not (root / filename).exists()]
    if missing:
        return OrchestrationCheck(
            "calculator files",
            False,
            "missing under calculators dir: " + ", ".join(missing),
        )
    return OrchestrationCheck(
        "calculator files",
        True,
        f"{len(expected)} calculator file(s) present",
    )


def _check_scaffold_spec_roundtrip(product: registry.ProductConfig) -> OrchestrationCheck:
    spec = product_to_spec(product)
    try:
        rebuilt = registry.ProductConfig(
            product_id=spec["product_id"],
            display_name=spec["display_name"],
            version=spec["version"],
            aliases=tuple(spec["aliases"]),
            historical_names=tuple(spec["historical_names"]),
            required_params=tuple(spec["required_params"]),
            param_map={key: tuple(value) for key, value in spec["param_map"].items()},
            delivery_city_cell=tuple(spec["delivery_city_cell"]),
            yougile_column=spec["yougile_column"],
            calculator_file=spec["calculator_file"],
            calculator_titles=tuple(spec["calculator_titles"]),
            calculator_variants=dict(spec["calculator_variants"]),
            defaults=dict(spec["defaults"]),
            critical_fields=frozenset(spec["critical_fields"]),
            quantity_param=spec["quantity_param"],
            normalize_length_param=spec["normalize_length_param"],
            length_routing=(
                None
                if spec["length_routing"] is None
                else registry.LengthRoutingRule(**spec["length_routing"])
            ),
            defaults_confirmation_fields=tuple(spec["defaults_confirmation_fields"]),
        )
    except registry.ProductConfigError as exc:
        return OrchestrationCheck("scaffold spec", False, str(exc), "needs_rework")

    if rebuilt != product:
        return OrchestrationCheck(
            "scaffold spec",
            False,
            "ProductConfig roundtrip changed data",
            "needs_rework",
        )
    return OrchestrationCheck("scaffold spec", True, "ProductConfig can be represented as a scaffold spec")


def _check_skill_contracts(selected_skills: tuple[str, ...]) -> OrchestrationCheck:
    findings = skill_contract_qa.check_skill_contracts()
    if findings:
        return OrchestrationCheck(
            "skill contracts",
            False,
            "; ".join(findings),
            "needs_rework",
        )

    missing = [
        skill_name
        for skill_name in selected_skills
        if f"### {skill_name}" not in skill_contract_qa.INDEX_PATH.read_text(encoding="utf-8")
    ]
    if missing:
        return OrchestrationCheck(
            "skill contracts",
            False,
            "selected skills missing from INDEX.md: " + ", ".join(missing),
            "needs_rework",
        )
    return OrchestrationCheck(
        "skill contracts",
        True,
        "selected skills are present in INDEX.md and skill contracts pass QA",
    )


def _acceptance_result(checks: tuple[OrchestrationCheck, ...]) -> AcceptanceResult:
    failed = [check.failure_result for check in checks if not check.passed]
    if not failed:
        return "accepted"
    for result in ("blocked", "manual_required", "needs_rework"):
        if result in failed:
            return result
    return "needs_rework"


def _unique_calculator_files(product: registry.ProductConfig) -> tuple[str, ...]:
    filenames = [product.calculator_file, *product.calculator_variants.values()]
    return tuple(dict.fromkeys(filenames))


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item.strip()]
