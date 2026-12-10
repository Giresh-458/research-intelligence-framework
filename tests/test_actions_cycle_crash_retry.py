"""deploy/actions_cycle.sh retries a crashed slice, but not an ordinary failure."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Stands in for `python`: the first run_cycle.py slices exit with FAKE_CODE for
# FAKE_FAILS attempts, then report a finished cycle.
FAKE_PYTHON = """#!/usr/bin/env bash
if [ "$1" = "-" ]; then exec "$REAL_PYTHON" "$@"; fi
if [ "${2:-}" = "--status" ]; then exit 0; fi
n=$(cat attempts 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > attempts
if [ "$n" -le "$FAKE_FAILS" ]; then exit "$FAKE_CODE"; fi
printf '{\\n  "status": "cycle_complete"\\n}\\n'
"""


def run_script(tmp_path: Path, *, code: int, fails: int):
    (tmp_path / "deploy").mkdir()
    shutil.copy(ROOT / "deploy" / "actions_cycle.sh", tmp_path / "deploy")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "python"
    fake.write_text(FAKE_PYTHON, encoding="utf-8", newline="\n")
    fake.chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
        cwd=tmp_path, check=True,
    )
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "REAL_PYTHON": sys.executable,
        "FAKE_CODE": str(code),
        "FAKE_FAILS": str(fails),
    }
    result = subprocess.run(
        ["bash", "deploy/actions_cycle.sh"], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=120,
    )
    return result, int((tmp_path / "attempts").read_text())


pytestmark = pytest.mark.skipif(os.name == "nt", reason="the cloud runner script runs on Linux")


def test_crashed_slice_is_retried_and_the_run_succeeds(tmp_path):
    result, attempts = run_script(tmp_path, code=134, fails=1)
    assert result.returncode == 0, result.stdout + result.stderr
    assert attempts == 2


def test_repeated_crashes_still_fail_the_run(tmp_path):
    result, attempts = run_script(tmp_path, code=134, fails=99)
    assert result.returncode == 2
    assert attempts == 3  # first try plus two retries


def test_ordinary_error_is_not_retried(tmp_path):
    result, attempts = run_script(tmp_path, code=1, fails=99)
    assert result.returncode == 2
    assert attempts == 1
