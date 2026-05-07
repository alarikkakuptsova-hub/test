from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LLM_QUALITY_TESTS = (
    "tests/test_llm_mapping.py",
    "tests/test_product_registry.py",
)


def main() -> int:
    command = [sys.executable, "-m", "pytest", *LLM_QUALITY_TESTS]
    completed = subprocess.run(command, cwd=ROOT)
    return int(completed.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
