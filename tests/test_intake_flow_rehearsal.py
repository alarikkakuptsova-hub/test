from __future__ import annotations

from tests._intake_harness.scenarios import ScenarioOutcome
from scripts import intake_flow_rehearsal


def test_print_report_lists_each_scenario_and_total(capsys):
    outcomes = [
        ScenarioOutcome(name="one", passed=True, elapsed=0.12),
        ScenarioOutcome(name="two", passed=False, elapsed=0.34, errors=["expected x"]),
    ]

    intake_flow_rehearsal.print_report(outcomes)

    output = capsys.readouterr().out
    assert "=== intake-flow-rehearsal ===" in output
    assert "[1/2] one" in output
    assert "PASS" in output
    assert "[2/2] two" in output
    assert "FAIL" in output
    assert "expected x" in output
    assert "Total: 1/2 in 0.5s" in output


def test_main_returns_zero_when_all_scenarios_pass(monkeypatch):
    async def fake_run_all():
        return [ScenarioOutcome(name="ok", passed=True, elapsed=0.0)]

    monkeypatch.setattr(intake_flow_rehearsal, "run_all", fake_run_all)

    assert intake_flow_rehearsal.main() == 0


def test_main_returns_nonzero_when_any_scenario_fails(monkeypatch):
    async def fake_run_all():
        return [
            ScenarioOutcome(name="ok", passed=True, elapsed=0.0),
            ScenarioOutcome(name="bad", passed=False, elapsed=0.0, errors=["boom"]),
        ]

    monkeypatch.setattr(intake_flow_rehearsal, "run_all", fake_run_all)

    assert intake_flow_rehearsal.main() == 1
