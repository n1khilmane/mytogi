"""Smoke coverage for the unified eval runner CLI.

The dry-run test is free and runs in the default suite. The live test is
opt-in (`pytest -m eval`) and runs the runner in a SUBPROCESS with conftest's
invalid-key override stripped, so the real GEMINI_API_KEY from .env applies.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_cli(args, strip_key=False):
    env = dict(os.environ)
    if strip_key:
        env.pop("GEMINI_API_KEY", None)  # fall back to .env (real key)
    return subprocess.run(
        [sys.executable, "-m", "tests.eval_runner", *args],
        capture_output=True, text=True, cwd=str(BACKEND_DIR), env=env, timeout=900,
    )


def test_dry_run_reports_counts_and_cost():
    result = _run_cli(["--flow", "all", "--dry-run"])
    assert result.returncode == 0, result.stderr[-2000:]
    assert "commitment_detection" in result.stdout
    assert "TOTAL" in result.stdout


@pytest.mark.eval
def test_live_outbound_question_eval():
    result = _run_cli(["--flow", "outbound_question", "--limit", "2"], strip_key=True)
    assert result.returncode == 0, (result.stdout[-2000:], result.stderr[-2000:])
    assert "accuracy" in result.stdout
