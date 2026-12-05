"""Mutation check: with the resume call removed, the resume test must fail.

Confirms the integration test really exercises the checkpoint rather than passing
for an unrelated reason.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "agents" / "failure_agent.py"
TEST = "tests/test_checkpoint_resume_integration.py::test_second_attempt_skips_sources_finished_by_the_first"


def test_resume_test_fails_without_the_resume_call():
    original = TARGET.read_text(encoding="utf-8")
    mutated = original.replace("_resumed = resume(_run_id, \"failure\", source.url, FailureDocument)",
                               "_resumed = None")
    assert mutated != original, "mutation did not apply"
    TARGET.write_text(mutated, encoding="utf-8")
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", TEST, "-q", "-p", "no:cacheprovider"],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
        )
    finally:
        TARGET.write_text(original, encoding="utf-8")

    assert completed.returncode != 0, (
        "the resume test passed even with resume() disabled — it is not testing the checkpoint"
    )
