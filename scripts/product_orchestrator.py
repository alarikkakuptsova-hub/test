from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot.config import config  # noqa: E402
from bot.products.orchestrator import (  # noqa: E402
    TEST_PRODUCT_ID,
    orchestrate_all_products,
    orchestrate_existing_product,
    orchestrate_product_spec,
    render_product_interview,
    render_reports_summary,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the product onboarding orchestrator readiness checks."
    )
    parser.add_argument(
        "product",
        nargs="?",
        default=TEST_PRODUCT_ID,
        help="Product id, display name, or alias. Defaults to the test product: ac_boxes.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run readiness checks for every ProductConfig in the registry.",
    )
    parser.add_argument(
        "--spec",
        help="Path to a JSON product spec to validate before adding it to the registry.",
    )
    parser.add_argument(
        "--add-product",
        metavar="SPEC_PATH",
        help=(
            "Run the full add-product scenario for a candidate JSON spec: build the "
            "ProductConfig, orchestrate readiness checks, and print scaffold, "
            "checklist, selected skills, acceptance result, and blockers."
        ),
    )
    parser.add_argument(
        "--interview",
        metavar="PRODUCT_NAME",
        help="Print the product onboarding interview assignment before creating a spec.",
    )
    parser.add_argument(
        "--calculators-dir",
        default=config.CALCULATORS_DIR,
        help="Directory with calculator workbooks.",
    )
    args = parser.parse_args(argv)

    if args.interview:
        print(render_product_interview(args.interview))
        return 0

    if args.add_product:
        report = orchestrate_product_spec(
            args.add_product,
            calculators_dir=args.calculators_dir,
        )
        print(report.render())
        return 0 if report.acceptance_result == "accepted" else 1

    if args.spec:
        report = orchestrate_product_spec(args.spec, calculators_dir=args.calculators_dir)
        print(report.render())
        return 0 if report.ready else 1

    if args.all:
        reports = orchestrate_all_products(calculators_dir=args.calculators_dir)
        print(render_reports_summary(reports))
        return 0 if all(report.ready for report in reports) else 1

    try:
        report = orchestrate_existing_product(
            args.product,
            calculators_dir=args.calculators_dir,
        )
    except KeyError:
        print(f"ERROR: unknown product: {args.product}", file=sys.stderr)
        return 1

    print(report.render())
    return 0 if report.ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
