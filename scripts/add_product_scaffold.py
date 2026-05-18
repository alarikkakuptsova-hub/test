from __future__ import annotations

import argparse
import json
import pprint
import re
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot.products import registry  # noqa: E402
from bot.products.fixtures import PARAM_EXAMPLES  # noqa: E402


REQUIRED_FIELDS = (
    "product_id",
    "display_name",
    "aliases",
    "required_params",
    "param_map",
    "delivery_city_cell",
    "yougile_column",
    "calculator_file",
    "calculator_titles",
)

EXAMPLE_SPEC: dict[str, Any] = {
    "product_id": "sample_product",
    "display_name": "Тестовый продукт",
    "version": 1,
    "aliases": ["тестовый продукт", "тест"],
    "historical_names": [],
    "required_params": ["длина", "ширина"],
    "param_map": {
        "длина": ["КП", "B5"],
        "ширина": ["КП", "B6"],
    },
    "delivery_city_cell": ["КП", "B1"],
    "yougile_column": "00000000-0000-0000-0000-000000000000",
    "calculator_file": "calculator.xlsx",
    "calculator_titles": ["Calculator card title"],
    "defaults": {},
    "critical_fields": ["delivery_date", "client_name"],
    "quantity_param": None,
    "normalize_length_param": None,
    "length_routing": None,
    "defaults_confirmation_fields": [],
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a new product JSON spec and print a ProductConfig scaffold."
    )
    parser.add_argument("spec", nargs="?", help="Path to a JSON product spec.")
    parser.add_argument("--example", action="store_true", help="Print an example JSON spec.")
    args = parser.parse_args(argv)

    if args.example:
        print(json.dumps(EXAMPLE_SPEC, ensure_ascii=False, indent=2))
        return 0

    if not args.spec:
        parser.error("spec path is required unless --example is used")

    try:
        spec = _load_json(Path(args.spec))
        product = build_product_config(spec)
        validate_new_product(product)
        missing_fixture_examples = missing_param_examples(product)
    except ScaffoldError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except registry.ProductConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(render_product_config(product))
    print()
    print(render_checklist(product, missing_fixture_examples))
    return 2 if missing_fixture_examples else 0


class ScaffoldError(ValueError):
    pass


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ScaffoldError(f"spec file does not exist: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ScaffoldError(f"invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ScaffoldError("spec root must be a JSON object")
    return payload


def build_product_config(spec: dict[str, Any]) -> registry.ProductConfig:
    missing = [field for field in REQUIRED_FIELDS if field not in spec]
    if missing:
        raise ScaffoldError(f"missing required fields: {missing}")

    length_routing = spec.get("length_routing")
    routing_rule = None
    if length_routing is not None:
        if not isinstance(length_routing, dict):
            raise ScaffoldError("length_routing must be an object or null")
        routing_rule = registry.LengthRoutingRule(
            param_name=_expect_str(length_routing, "param_name"),
            threshold_mm=int(length_routing["threshold_mm"]),
            target_product_id=_expect_str(length_routing, "target_product_id"),
        )

    return registry.ProductConfig(
        product_id=_expect_str(spec, "product_id"),
        display_name=_expect_str(spec, "display_name"),
        version=int(spec.get("version", 1)),
        aliases=_tuple_of_str(spec, "aliases"),
        historical_names=_tuple_of_str(spec, "historical_names", default=()),
        required_params=_tuple_of_str(spec, "required_params"),
        param_map=_param_map(spec.get("param_map")),
        delivery_city_cell=_cell_tuple(spec.get("delivery_city_cell"), "delivery_city_cell"),
        yougile_column=_expect_str(spec, "yougile_column"),
        calculator_file=_expect_str(spec, "calculator_file"),
        calculator_titles=_tuple_of_str(spec, "calculator_titles"),
        calculator_variants=_dict_of_str(spec.get("calculator_variants", {}), "calculator_variants"),
        defaults=_dict(spec.get("defaults", {}), "defaults"),
        critical_fields=frozenset(_tuple_of_str(
            spec,
            "critical_fields",
            default=("delivery_date", "client_name"),
        )),
        quantity_param=_optional_str(spec.get("quantity_param"), "quantity_param"),
        normalize_length_param=_optional_str(
            spec.get("normalize_length_param"),
            "normalize_length_param",
        ),
        length_routing=routing_rule,
        defaults_confirmation_fields=_tuple_of_str(
            spec,
            "defaults_confirmation_fields",
            default=(),
        ),
    )


def validate_new_product(product: registry.ProductConfig) -> None:
    registry.validate_registry((*registry.PRODUCTS, product))


def missing_param_examples(product: registry.ProductConfig) -> list[str]:
    return [param_name for param_name in product.required_params if param_name not in PARAM_EXAMPLES]


def render_product_config(product: registry.ProductConfig) -> str:
    lines = [
        "# Paste this block into bot/products/registry.py inside PRODUCTS:",
        "ProductConfig(",
        f"    product_id={product.product_id!r},",
        f"    display_name={product.display_name!r},",
        f"    version={product.version!r},",
        f"    aliases={_tuple_repr(product.aliases)},",
        f"    historical_names={_tuple_repr(product.historical_names)},",
        f"    required_params={_tuple_repr(product.required_params)},",
        f"    param_map={_dict_repr(product.param_map)},",
        f"    delivery_city_cell={product.delivery_city_cell!r},",
        f"    yougile_column={product.yougile_column!r},",
        f"    calculator_file={product.calculator_file!r},",
        f"    calculator_titles={_tuple_repr(product.calculator_titles)},",
    ]
    if product.defaults:
        lines.append(f"    defaults={_dict_repr(product.defaults)},")
    if product.calculator_variants:
        lines.append(f"    calculator_variants={_dict_repr(product.calculator_variants)},")
    if product.quantity_param:
        lines.append(f"    quantity_param={product.quantity_param!r},")
    if product.normalize_length_param:
        lines.append(f"    normalize_length_param={product.normalize_length_param!r},")
    if product.length_routing:
        lines.extend([
            "    length_routing=LengthRoutingRule(",
            f"        param_name={product.length_routing.param_name!r},",
            f"        threshold_mm={product.length_routing.threshold_mm!r},",
            f"        target_product_id={product.length_routing.target_product_id!r},",
            "    ),",
        ])
    if product.defaults_confirmation_fields:
        lines.append(
            f"    defaults_confirmation_fields={_tuple_repr(product.defaults_confirmation_fields)},"
        )
    if product.critical_fields != frozenset({"delivery_date", "client_name"}):
        lines.append(f"    critical_fields=frozenset({_tuple_repr(tuple(product.critical_fields))}),")
    lines.append("),")
    return "\n".join(lines)


def render_checklist(product: registry.ProductConfig, missing_examples: list[str]) -> str:
    lines = [
        "Checklist:",
        f"- Add ProductConfig `{product.product_id}` to bot/products/registry.py.",
        "- If extractor vocabulary changed, update bot/services/llm.py and tests.",
        "- Run: python scripts/llm_quality.py",
        "- Run: python scripts/pre_deploy_qa.py",
        "- Update project knowledge if routing, defaults, or external operations changed.",
    ]
    if missing_examples:
        lines.append(
            "- Add PARAM_EXAMPLES in bot/products/fixtures.py for: "
            + ", ".join(missing_examples)
        )
    else:
        lines.append("- Generated product intake fixtures already cover all required params.")
    return "\n".join(lines)


def render_test_plan(product: registry.ProductConfig, missing_examples: list[str]) -> str:
    lines = ["Test plan:"]
    if missing_examples:
        lines.append("- Add/verify PARAM_EXAMPLES for: " + ", ".join(missing_examples))
    else:
        lines.append("- PARAM_EXAMPLES already cover all required params.")
    lines.extend([
        f"- Add generated fixture coverage for product_id: {product.product_id}",
        "- Add deterministic extraction test for required params: "
        + ", ".join(product.required_params),
        f"- Add intake FSM dry-run scenario for product: {product.display_name}",
        "- Run: python -m pytest tests/test_product_orchestrator.py "
        "tests/test_add_product_scaffold.py -q",
        "- Run: python scripts/llm_quality.py",
        "- Run: python scripts/pre_deploy_qa.py",
    ])
    return "\n".join(lines)


def _expect_str(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ScaffoldError(f"{key} must be a non-empty string")
    return value


def _optional_str(value: Any, key: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ScaffoldError(f"{key} must be a non-empty string or null")
    return value


def _tuple_of_str(
    payload: dict[str, Any],
    key: str,
    default: tuple[str, ...] | None = None,
) -> tuple[str, ...]:
    value = payload.get(key, default)
    if not isinstance(value, (list, tuple)):
        raise ScaffoldError(f"{key} must be a list of strings")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ScaffoldError(f"{key} must contain only non-empty strings")
    return tuple(value)


def _dict(value: Any, key: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ScaffoldError(f"{key} must be an object")
    return dict(value)


def _dict_of_str(value: Any, key: str) -> dict[str, str]:
    raw = _dict(value, key)
    for item_key, item_value in raw.items():
        if not isinstance(item_key, str) or not item_key.strip():
            raise ScaffoldError(f"{key} keys must be non-empty strings")
        if not isinstance(item_value, str) or not item_value.strip():
            raise ScaffoldError(f"{key}.{item_key} must be a non-empty string")
    return dict(raw)


def _param_map(value: Any) -> dict[str, tuple[str, str]]:
    raw = _dict(value, "param_map")
    return {param_name: _cell_tuple(cell, f"param_map.{param_name}") for param_name, cell in raw.items()}


def _cell_tuple(value: Any, key: str) -> tuple[str, str]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ScaffoldError(f"{key} must be a two-item [sheet, cell] list")
    sheet, cell = value
    if not isinstance(sheet, str) or not sheet.strip() or not isinstance(cell, str):
        raise ScaffoldError(f"{key} must contain string sheet and cell values")
    if not re.match(r"^[A-Z]+[1-9][0-9]*$", cell):
        raise ScaffoldError(f"{key} cell must look like an Excel cell reference: {cell!r}")
    return (sheet, cell)


def _tuple_repr(value: tuple[str, ...]) -> str:
    return pprint.pformat(value, width=100, sort_dicts=False)


def _dict_repr(value: dict[str, Any]) -> str:
    return pprint.pformat(value, width=100, sort_dicts=False)


if __name__ == "__main__":
    raise SystemExit(main())
