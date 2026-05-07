from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python scripts/local_model_quality.py <ollama-model>")
        return 2

    env = os.environ.copy()
    env["OLLAMA_MODEL"] = sys.argv[1]
    command = [sys.executable, "scripts/llm_quality.py"]
    completed = subprocess.run(command, cwd=ROOT, env=env)
    return int(completed.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
