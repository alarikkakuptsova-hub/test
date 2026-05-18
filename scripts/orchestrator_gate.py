from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

TARGETED_REGRESSION_TESTS = (
    "tests/test_llm_mapping.py::test_extract_params_accepts_standalone_known_delivery_city",
    "tests/test_llm_mapping.py::test_extract_params_accepts_delivery_context_city_without_ollama",
    "tests/test_llm_mapping.py::test_extract_params_accepts_live_sergiev_posad_reply",
    "tests/test_intake_logic.py::test_completed_caption_stays_business_focused",
    "tests/test_intake_logic.py::test_completed_response_sends_pdf_when_file_exists",
    "tests/test_intake_logic.py::test_ac_box_illustration_is_sent_only_on_initial_missing_prompt",
    "tests/test_intake_logic.py::test_ac_boxes_confirmation_sends_size_illustration",
    "tests/test_intake_logic.py::test_ac_boxes_missing_defaults_variant_to_extension_and_notifies_manager",
    "tests/test_intake_logic.py::test_ac_boxes_default_variant_notice_is_sent_with_html",
    "tests/test_intake_logic.py::test_ac_boxes_missing_prompt_without_extension_button_accepts_variant",
    "tests/test_intake_logic.py::test_ac_boxes_initial_missing_prompt_shows_without_extension_button",
    "tests/test_intake_logic.py::test_ac_boxes_ordered_dimensions_answer_fills_width_height_depth",
    "tests/test_intake_logic.py::test_answer_missing_param_does_not_treat_company_as_city",
    "tests/test_intake_logic.py::test_retry_button_restores_latest_draft_after_restart",
    "tests/test_intake_logic.py::test_new_text_does_not_offer_resume_for_cancelled_draft",
    "tests/test_intake_logic.py::test_cancelall_then_new_ready_intake_does_not_offer_cancelled_draft",
    "tests/test_db.py::test_get_latest_request_draft_ignores_cancelled",
)
TARGETED_BASETEMP = "tests_artifacts/orchestrator-gate"
TARGETED_BASETEMP_MAX_AGE_SECONDS = 24 * 60 * 60


def targeted_basetemp() -> str:
    return f"{TARGETED_BASETEMP}-{os.getpid()}"


def cleanup_targeted_basetemps(max_age_seconds: int = TARGETED_BASETEMP_MAX_AGE_SECONDS) -> None:
    artifacts_dir = ROOT / "tests_artifacts"
    if not artifacts_dir.exists():
        return
    cutoff = time.time() - max_age_seconds
    for path in artifacts_dir.glob("orchestrator-gate-*"):
        if not path.is_dir():
            continue
        try:
            if path.stat().st_mtime > cutoff:
                continue
            shutil.rmtree(path)
        except OSError:
            # Windows can keep pytest temp dirs locked after a process exits.
            # Cleanup is best-effort and must never make the gate red.
            continue


def _run(command: list[str]) -> int:
    print("+ " + " ".join(command))
    completed = subprocess.run(command, cwd=ROOT)
    return int(completed.returncode)


def main() -> int:
    cleanup_targeted_basetemps()
    gates = (
        [sys.executable, "scripts/product_orchestrator.py", "--all"],
        [
            sys.executable,
            "-m",
            "pytest",
            f"--basetemp={targeted_basetemp()}",
            *TARGETED_REGRESSION_TESTS,
        ],
    )
    for command in gates:
        return_code = _run(command)
        if return_code != 0:
            return return_code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
