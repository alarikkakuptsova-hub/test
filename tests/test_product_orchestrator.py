from __future__ import annotations

import json

from pathlib import Path

from bot.products import registry
from bot.products.orchestrator import (
    TEST_PRODUCT_ID,
    orchestrate_all_products,
    orchestrate_existing_product,
    orchestrate_product_spec,
    product_to_spec,
    render_product_interview,
    render_reports_summary,
    resolve_product,
)
from scripts import product_orchestrator


def test_ac_boxes_is_the_orchestrator_test_product(tmp_path: Path) -> None:
    product = registry.get_product(TEST_PRODUCT_ID)
    _touch_calculators(tmp_path, product)

    report = orchestrate_existing_product(TEST_PRODUCT_ID, calculators_dir=tmp_path)

    assert report.product.product_id == "ac_boxes"
    assert report.ready is True
    assert report.acceptance_result == "accepted"
    assert report.selected_skills == (
        "project-knowledge",
        "product-add-orchestrator",
        "intake-field-extraction",
    )
    assert {check.name for check in report.checks} == {
        "skill contracts",
        "registry contract",
        "generated fixtures",
        "deterministic extraction",
        "calculator files",
        "scaffold spec",
    }
    assert "python scripts/pre_deploy_qa.py" in report.next_commands


def test_orchestrator_accepts_product_display_name(tmp_path: Path) -> None:
    product = registry.get_product("ac_boxes")
    _touch_calculators(tmp_path, product)

    report = orchestrate_existing_product(product.display_name, calculators_dir=tmp_path)

    assert report.ready is True
    assert report.product.product_id == "ac_boxes"


def test_orchestrator_blocks_when_calculator_file_is_missing(tmp_path: Path) -> None:
    report = orchestrate_existing_product("ac_boxes", calculators_dir=tmp_path)

    assert report.ready is False
    calculator_check = next(check for check in report.checks if check.name == "calculator files")
    assert calculator_check.passed is False
    assert "missing under calculators dir" in calculator_check.detail


def test_product_spec_roundtrip_includes_ac_box_variants() -> None:
    product = registry.get_product("ac_boxes")

    spec = product_to_spec(product)

    assert spec["product_id"] == "ac_boxes"
    assert spec["calculator_variants"] == dict(product.calculator_variants)
    assert spec["required_params"] == list(product.required_params)


def test_cli_defaults_to_ac_boxes(tmp_path: Path, capsys) -> None:
    product = registry.get_product("ac_boxes")
    _touch_calculators(tmp_path, product)

    result = product_orchestrator.main(["--calculators-dir", str(tmp_path)])
    output = capsys.readouterr().out

    assert result == 0
    assert "Product orchestration: ac_boxes" in output
    assert "Status: ready" in output
    assert "Acceptance result: accepted" in output
    assert "Selected skills: project-knowledge, product-add-orchestrator, intake-field-extraction" in output


def test_orchestrator_all_reports_every_registry_product(tmp_path: Path) -> None:
    for product in registry.PRODUCTS:
        _touch_calculators(tmp_path, product)

    reports = orchestrate_all_products(calculators_dir=tmp_path)
    summary = render_reports_summary(reports)

    assert {report.product.product_id for report in reports} == {
        product.product_id for product in registry.PRODUCTS
    }
    assert all(report.ready for report in reports)
    assert f"Status: {len(registry.PRODUCTS)}/{len(registry.PRODUCTS)} ready" in summary
    assert "- ac_boxes: ready" in summary


def test_cli_all_mode_reports_batch(tmp_path: Path, capsys) -> None:
    for product in registry.PRODUCTS:
        _touch_calculators(tmp_path, product)

    result = product_orchestrator.main(["--all", "--calculators-dir", str(tmp_path)])
    output = capsys.readouterr().out

    assert result == 0
    assert "Product orchestration batch" in output
    assert "- ac_boxes: ready" in output


def test_cli_all_mode_fails_when_any_product_is_blocked(tmp_path: Path, capsys) -> None:
    result = product_orchestrator.main(["--all", "--calculators-dir", str(tmp_path)])
    output = capsys.readouterr().out

    assert result == 1
    assert "Product orchestration batch" in output
    assert "blocked" in output


def test_orchestrator_spec_reports_candidate_ready(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)

    assert report.ready is True
    assert report.acceptance_result == "accepted"
    assert report.product is not None
    assert report.product.product_id == "new_test_product"
    assert any(check.name == "alias research handoff" and check.passed for check in report.checks)
    assert "ProductConfig(" in (report.scaffold or "")
    assert "Generated product intake fixtures already cover all required params" in (
        report.checklist or ""
    )


def test_orchestrator_spec_blocks_registry_conflict(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec["product_id"] = "ac_boxes"
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)

    assert report.ready is False
    conflict = next(check for check in report.checks if check.name == "registry conflict")
    assert conflict.passed is False
    assert "duplicate product_id" in conflict.detail


def test_orchestrator_spec_requires_alias_research_handoff(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec.pop("alias_research")
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)

    assert report.ready is False
    handoff = next(check for check in report.checks if check.name == "alias research handoff")
    assert handoff.passed is False
    assert "missing alias_research" in handoff.detail


def test_orchestrator_spec_rejects_unconfirmed_product_alias(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec["aliases"].append("неподтвержденный alias")
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)

    assert report.ready is False
    handoff = next(check for check in report.checks if check.name == "alias research handoff")
    assert handoff.passed is False
    assert "not confirmed" in handoff.detail


def test_orchestrator_spec_accepts_faraday_alias_research_handoff(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec["alias_research"]["researcher"] = "Faraday"
    spec["alias_research"]["recommendation"] = "Use only the selected safe alias."
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)

    assert report.ready is True
    handoff = next(check for check in report.checks if check.name == "alias research handoff")
    assert handoff.passed is True
    assert "Faraday handoff" in handoff.detail


def test_orchestrator_spec_reports_missing_fixture_examples(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec["required_params"] = ["нестандартный_параметр"]
    spec["param_map"] = {"нестандартный_параметр": ["КП", "B5"]}
    spec["normalize_length_param"] = None
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)

    assert report.ready is False
    fixture_check = next(check for check in report.checks if check.name == "fixture examples")
    assert fixture_check.passed is False
    assert "нестандартный_параметр" in fixture_check.detail


def test_cli_spec_mode_reports_candidate(tmp_path: Path, capsys) -> None:
    spec = _candidate_spec()
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    result = product_orchestrator.main([
        "--spec",
        str(spec_path),
        "--calculators-dir",
        str(tmp_path),
    ])
    output = capsys.readouterr().out

    assert result == 0
    assert "Product candidate orchestration: new_test_product" in output
    assert "Status: ready" in output
    assert "Acceptance result: accepted" in output


def test_add_product_cli_accepts_valid_spec(tmp_path: Path, capsys) -> None:
    spec = _candidate_spec()
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    result = product_orchestrator.main([
        "--add-product",
        str(spec_path),
        "--calculators-dir",
        str(tmp_path),
    ])
    output = capsys.readouterr().out

    assert result == 0
    assert "Product candidate orchestration: new_test_product" in output
    assert "Acceptance result: accepted" in output
    assert "Scaffold:" in output
    assert "Checklist:" in output
    assert "Next commands:" in output


def test_add_product_cli_returns_nonzero_for_invalid_spec(tmp_path: Path, capsys) -> None:
    spec = _candidate_spec()
    del spec["product_id"]
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")

    result = product_orchestrator.main([
        "--add-product",
        str(spec_path),
        "--calculators-dir",
        str(tmp_path),
    ])
    output = capsys.readouterr().out

    assert result == 1
    assert "Acceptance result: needs_rework" in output
    assert "Blockers:" in output
    assert "needs_rework: spec build" in output


def test_candidate_report_renders_next_commands(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)
    rendered = report.render()

    assert report.next_commands
    assert "Next commands:" in rendered
    assert "python scripts/pre_deploy_qa.py" in rendered
    assert f"python scripts/product_orchestrator.py --spec {spec_path}" in rendered


def test_candidate_report_includes_acceptance_result_and_selected_skills(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)
    rendered = report.render()

    assert "Acceptance result: accepted" in rendered
    assert (
        "Selected skills: project-knowledge, product-add-orchestrator, intake-field-extraction"
        in rendered
    )


def test_candidate_report_renders_test_plan(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)
    rendered = report.render()

    assert report.test_plan is not None
    assert "Test plan:" in rendered
    assert "Add generated fixture coverage for product_id: new_test_product" in rendered
    assert "Add intake FSM dry-run scenario for product: Новый тестовый продукт" in rendered
    assert "PARAM_EXAMPLES already cover all required params." in rendered
    assert (
        "Run: python -m pytest tests/test_product_orchestrator.py "
        "tests/test_add_product_scaffold.py -q" in rendered
    )
    # Test plan must sit between Checklist and Blockers/Next commands.
    assert rendered.index("Checklist:") < rendered.index("Test plan:")
    assert rendered.index("Test plan:") < rendered.index("Next commands:")


def test_candidate_test_plan_names_missing_param_examples(tmp_path: Path) -> None:
    spec = _candidate_spec()
    spec["required_params"] = ["нестандартный_параметр"]
    spec["param_map"] = {"нестандартный_параметр": ["КП", "B5"]}
    spec["normalize_length_param"] = None
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    report = orchestrate_product_spec(spec_path, calculators_dir=tmp_path)

    assert report.test_plan is not None
    assert "Add/verify PARAM_EXAMPLES for: нестандартный_параметр" in report.test_plan
    assert "PARAM_EXAMPLES already cover all required params." not in report.test_plan


def test_add_product_cli_outputs_test_plan(tmp_path: Path, capsys) -> None:
    spec = _candidate_spec()
    spec_path = tmp_path / "candidate.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (tmp_path / spec["calculator_file"]).write_bytes(b"test workbook placeholder")

    result = product_orchestrator.main([
        "--add-product",
        str(spec_path),
        "--calculators-dir",
        str(tmp_path),
    ])
    output = capsys.readouterr().out

    assert result == 0
    assert "Test plan:" in output
    assert "Add deterministic extraction test for required params: длина, ширина" in output


def test_interview_assignment_contains_seven_blocks() -> None:
    text = render_product_interview("Короба кондиционеров")

    assert "Product onboarding interview: Короба кондиционеров" in text
    assert "1. Идентичность продукта" in text
    assert "7. Проверка готовности" in text
    assert "Do not invent product business rules" in text
    assert "Do not deviate from docs/improvement-roadmap.md" in text
    assert "review work/backlog.md" in text
    assert "Telegram UX, buttons, routers, and scheduled jobs unchanged" in text
    assert "product-alias-researcher" in text
    assert "Faraday" in text
    assert "alias_research handoff" in text
    assert "drawing-selector" in text


def test_cli_interview_mode_prints_assignment(capsys) -> None:
    result = product_orchestrator.main(["--interview", "Короба кондиционеров"])
    output = capsys.readouterr().out

    assert result == 0
    assert "Product onboarding interview: Короба кондиционеров" in output
    assert "After interview:" in output


def test_resolve_product_rejects_unknown_product() -> None:
    try:
        resolve_product("unknown-product")
    except KeyError as exc:
        assert exc.args == ("unknown-product",)
    else:
        raise AssertionError("unknown product should be rejected")


def _touch_calculators(root: Path, product: registry.ProductConfig) -> None:
    filenames = [product.calculator_file, *product.calculator_variants.values()]
    for filename in set(filenames):
        (root / filename).write_bytes(b"test workbook placeholder")


def _candidate_spec() -> dict:
    return {
        "product_id": "new_test_product",
        "display_name": "Новый тестовый продукт",
        "version": 1,
        "aliases": ["новый тестовый продукт"],
        "alias_research": {
            "researcher": "product-alias-researcher",
            "strong_aliases": ["новый тестовый продукт"],
            "selected_aliases": ["новый тестовый продукт"],
            "risky_aliases": [],
            "sources": ["https://example.com/product"],
        },
        "historical_names": [],
        "required_params": ["длина", "ширина"],
        "param_map": {
            "длина": ["КП", "B5"],
            "ширина": ["КП", "B6"],
        },
        "delivery_city_cell": ["КП", "B1"],
        "yougile_column": "test-column",
        "calculator_file": "candidate-calculator.xlsx",
        "calculator_titles": ["Candidate calculator"],
        "defaults": {},
        "critical_fields": ["delivery_date", "client_name"],
        "quantity_param": None,
        "normalize_length_param": "длина",
        "length_routing": None,
        "defaults_confirmation_fields": [],
    }
