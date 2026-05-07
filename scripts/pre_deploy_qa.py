from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    gates = (
        [sys.executable, "scripts/llm_quality.py"],
        [sys.executable, "-m", "pytest", "tests"],
    )
    for command in gates:
        completed = subprocess.run(command, cwd=ROOT)
        if completed.returncode != 0:
            return int(completed.returncode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
