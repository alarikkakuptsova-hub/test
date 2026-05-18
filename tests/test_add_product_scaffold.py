from __future__ import annotations

import json

from scripts import add_product_scaffold


def _valid_spec() -> dict:
    return {
        "product_id": "test_product",
        "display_name": "Тестовый продукт",
        "version": 1,
        "aliases": ["тестовый продукт"],
        "historical_names": [],
        "required_params": ["длина", "ширина"],
        "param_map": {
            "длина": ["КП", "B5"],
            "ширина": ["КП", "B6"],
        },
        "delivery_city_cell": ["КП", "B1"],
        "yougile_column": "test-column",
        "calculator_file": "calculator.xlsx",
        "calculator_variants": {},
        "calculator_titles": ["Calculator card"],
        "defaults": {},
        "critical_fields": ["delivery_date", "client_name"],
        "quantity_param": None,
        "normalize_length_param": "длина",
        "length_routing": None,
        "defaults_confirmation_fields": [],
    }


def test_build_product_config_and_render_scaffold():
    product = add_product_scaffold.build_product_config(_valid_spec())

    add_product_scaffold.validate_new_product(product)
    rendered = add_product_scaffold.render_product_config(product)
    checklist = add_product_scaffold.render_checklist(
        product,
        add_product_scaffold.missing_param_examples(product),
    )

    assert "ProductConfig(" in rendered
    assert "product_id='test_product'" in rendered
    assert "normalize_length_param='длина'" in rendered
    assert "Generated product intake fixtures already cover all required params" in checklist


def test_validate_new_product_rejects_duplicate_alias():
    spec = _valid_spec()
    spec["aliases"] = ["балкон"]
    product = add_product_scaffold.build_product_config(spec)

    try:
        add_product_scaffold.validate_new_product(product)
    except Exception as exc:
        assert "belongs to both" in str(exc)
    else:
        raise AssertionError("duplicate alias should be rejected")


def test_missing_param_examples_are_reported():
    spec = _valid_spec()
    spec["required_params"] = ["нестандартный_параметр"]
    spec["param_map"] = {"нестандартный_параметр": ["КП", "B5"]}
    spec["normalize_length_param"] = None
    product = add_product_scaffold.build_product_config(spec)

    missing = add_product_scaffold.missing_param_examples(product)
    checklist = add_product_scaffold.render_checklist(product, missing)

    assert missing == ["нестандартный_параметр"]
    assert "bot/products/fixtures.py" in checklist


def test_build_product_config_preserves_calculator_variants():
    spec = _valid_spec()
    spec["calculator_variants"] = {
        "main": "calculator.xlsx",
        "alternate": "alternate.xlsx",
    }

    product = add_product_scaffold.build_product_config(spec)
    rendered = add_product_scaffold.render_product_config(product)

    assert product.calculator_variants == {
        "main": "calculator.xlsx",
        "alternate": "alternate.xlsx",
    }
    assert "calculator_variants=" in rendered
    assert "alternate.xlsx" in rendered


def test_render_test_plan_reports_param_example_state():
    covered_product = add_product_scaffold.build_product_config(_valid_spec())
    covered_plan = add_product_scaffold.render_test_plan(
        covered_product,
        add_product_scaffold.missing_param_examples(covered_product),
    )

    assert covered_plan.startswith("Test plan:")
    assert "PARAM_EXAMPLES already cover all required params." in covered_plan
    assert "product_id: test_product" in covered_plan

    spec = _valid_spec()
    spec["required_params"] = ["нестандартный_параметр"]
    spec["param_map"] = {"нестандартный_параметр": ["КП", "B5"]}
    spec["normalize_length_param"] = None
    missing_product = add_product_scaffold.build_product_config(spec)
    missing_plan = add_product_scaffold.render_test_plan(
        missing_product,
        add_product_scaffold.missing_param_examples(missing_product),
    )

    assert "Add/verify PARAM_EXAMPLES for: нестандартный_параметр" in missing_plan


def test_main_prints_scaffold_from_json_file(capsys):
    spec_path = add_product_scaffold.ROOT / "data" / "temp" / "test-product-scaffold.json"
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path.write_text(json.dumps(_valid_spec(), ensure_ascii=False), encoding="utf-8")
    try:
        result = add_product_scaffold.main([str(spec_path)])
        output = capsys.readouterr().out

        assert result == 0
        assert "ProductConfig(" in output
        assert "python scripts/llm_quality.py" in output
    finally:
        if spec_path.exists():
            spec_path.unlink()
