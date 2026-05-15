from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from typing import Awaitable, Callable


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests._intake_harness import scenarios
from tests._intake_harness.scenarios import ScenarioOutcome


ScenarioFunc = Callable[[Path], Awaitable[tuple[dict, list[str]]]]


SCENARIOS: tuple[tuple[str, ScenarioFunc], ...] = (
    ("dry_run_no_drawing", scenarios.dry_run_no_drawing),
    ("flow_no_drawing", scenarios.flow_no_drawing),
    ("flow_with_drawing", scenarios.flow_with_drawing),
    ("cancel_during_processing", scenarios.cancel_during_processing),
    ("retry_after_acceptance_gap", scenarios.retry_after_acceptance_gap),
)


async def run_all() -> list[ScenarioOutcome]:
    outcomes: list[ScenarioOutcome] = []
    for name, func in SCENARIOS:
        outcomes.append(await scenarios.run_scenario(name, func))
    return outcomes


def print_report(outcomes: list[ScenarioOutcome]) -> None:
    print("=== intake-flow-rehearsal ===")
    for index, outcome in enumerate(outcomes, start=1):
        status = "PASS" if outcome.passed else "FAIL"
        print(f"[{index}/{len(outcomes)}] {outcome.name:<32} {status:<5} ({outcome.elapsed:.1f}s)")
        for error in outcome.errors:
            print(f"   {error}")
    passed = sum(1 for outcome in outcomes if outcome.passed)
    total_seconds = sum(outcome.elapsed for outcome in outcomes)
    print(f"Total: {passed}/{len(outcomes)} in {total_seconds:.1f}s")


def main() -> int:
    logging.getLogger("bot.handlers.intake").setLevel(logging.ERROR)
    outcomes = asyncio.run(run_all())
    print_report(outcomes)
    return 0 if all(outcome.passed for outcome in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
