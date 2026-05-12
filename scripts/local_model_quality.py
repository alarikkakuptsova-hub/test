from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot.services import llm  # noqa: E402


@dataclass(frozen=True)
class LiveQualityCase:
    name: str
    text: str
    expected_product: str
    expected_params: dict[str, str]
    expected_fields: dict[str, Any]


LIVE_CASES: tuple[LiveQualityCase, ...] = (
    LiveQualityCase(
        name="ac_boxes_voice_like",
        text=(
            "Короба кондиционеров без удлинителя для ЖК Аврора. Нужно 20 штук. "
            "Размер 900 на 600 на 550. Цвет графит. Клиент ООО Восток. "
            "Город Владивосток. Дата поставки 20.05.2026."
        ),
        expected_product=llm.PRODUCT_AC_BOXES,
        expected_params={
            "ширина": "900",
            "высота": "600",
            "глубина": "550",
            "цвет": "7024",
            "тип_короба": "without_extension",
        },
        expected_fields={
            "object_name": "ЖК Аврора",
            "client_name": "ООО Восток",
            "quantity": 20,
            "delivery_city": "Владивосток",
            "delivery_date": "20.05.2026",
        },
    ),
    LiveQualityCase(
        name="balcony_natural",
        text=(
            "Посчитай балконные ограждения на ЖК Семейный, длина 2000 миллиметров, "
            "три изделия, клиент ООО Ромашка, город Хабаровск, поставка 20.05.2026."
        ),
        expected_product=llm.PRODUCT_BALCONIES,
        expected_params={"длина": "2000"},
        expected_fields={
            "object_name": "ЖК Семейный",
            "client_name": "ООО Ромашка",
            "quantity": 3,
            "delivery_city": "Хабаровск",
            "delivery_date": "20.05.2026",
        },
    ),
    LiveQualityCase(
        name="reeched_facade_material",
        text=(
            "Для объекта ЖК Северный нужен реечный фасад длиной 3500 и высотой 1200, "
            "материал черный металл, пять секций, заказчик ИП Иванов, доставка во Владивосток 20.05.2026."
        ),
        expected_product=llm.PRODUCT_REECHED_FACADES,
        expected_params={"длина": "3500", "высота": "1200", "материал": "черный металл"},
        expected_fields={
            "object_name": "ЖК Северный",
            "client_name": "ИП Иванов",
            "quantity": 5,
            "delivery_city": "Владивосток",
            "delivery_date": "20.05.2026",
        },
    ),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run live Ollama extraction quality checks for one local model.")
    parser.add_argument("model", help="Ollama model name, for example qwen2.5:7b")
    parser.add_argument("--limit", type=int, default=None, help="Run only the first N live cases")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON report")
    args = parser.parse_args(argv)

    installed_error = _installed_model_error(args.model)
    if installed_error:
        if args.json:
            print(json.dumps({"model": args.model, "passed": 0, "total": 0, "error": installed_error}, ensure_ascii=False))
        else:
            print(installed_error)
        return 2

    llm.OLLAMA_MODEL = args.model
    cases = LIVE_CASES[: args.limit] if args.limit else LIVE_CASES
    results = [_run_case(case) for case in cases]
    passed = sum(1 for result in results if result["passed"])
    report = {
        "model": args.model,
        "passed": passed,
        "total": len(results),
        "results": results,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Live model quality: {args.model}")
        print(f"Score: {passed}/{len(results)}")
        for result in results:
            status = "PASS" if result["passed"] else "FAIL"
            print(f"- {status} {result['name']}")
            for error in result["errors"]:
                print(f"  - {error}")

    return 0 if passed == len(results) else 1


def _run_case(case: LiveQualityCase) -> dict[str, Any]:
    try:
        raw_response = llm._call_ollama(case.text, case.expected_product)
        result = llm._parse_response(raw_response, case.text)
    except Exception as exc:
        return {
            "name": case.name,
            "passed": False,
            "errors": [f"model_call_failed: {type(exc).__name__}: {exc}"],
            "result": None,
        }

    errors = _check_result(case, result)
    return {
        "name": case.name,
        "passed": not errors,
        "errors": errors,
        "result": _compact_result(result),
    }


def _installed_model_error(model: str) -> str | None:
    completed = subprocess.run(
        ["ollama", "list"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if completed.returncode != 0:
        return f"Cannot list Ollama models: {completed.stderr.strip() or completed.stdout.strip()}"
    installed = {line.split()[0] for line in completed.stdout.splitlines()[1:] if line.split()}
    if model not in installed:
        return f"Ollama model is not installed: {model}. Installed: {', '.join(sorted(installed)) or 'none'}"
    return None


def _check_result(case: LiveQualityCase, result: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if result.get("product_type") != case.expected_product:
        errors.append(f"product_type expected {case.expected_product!r}, got {result.get('product_type')!r}")

    params = result.get("params") if isinstance(result.get("params"), dict) else {}
    for key, expected in case.expected_params.items():
        actual = params.get(key)
        if str(actual) != str(expected):
            errors.append(f"params.{key} expected {expected!r}, got {actual!r}")

    for key, expected in case.expected_fields.items():
        actual = result.get(key)
        if str(actual) != str(expected):
            errors.append(f"{key} expected {expected!r}, got {actual!r}")
    return errors


def _compact_result(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "product_type": result.get("product_type"),
        "params": result.get("params"),
        "client_name": result.get("client_name"),
        "object_name": result.get("object_name"),
        "quantity": result.get("quantity"),
        "delivery_date": result.get("delivery_date"),
        "delivery_city": result.get("delivery_city"),
        "missing": result.get("missing"),
    }


if __name__ == "__main__":
    raise SystemExit(main())
