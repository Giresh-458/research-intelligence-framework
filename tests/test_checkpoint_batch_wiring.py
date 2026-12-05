"""Does the real batch-runner path publish the run id the checkpoints use?

The agents resolve their checkpoint from a context variable set by the batch
runner. If that variable were missing, every resume would silently no-op (the
checkpoint calls are guarded by `if _run_id:`), and nothing would look broken.
This drives the real execute_batch_run with a stub agent to prove the wiring.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import batch_runner
from core.source_checkpoints import checkpoint_path


def test_batch_runner_publishes_the_run_id_to_agents(monkeypatch, tmp_path):
    captured: dict[str, object] = {}

    def fake_agent(agent_name, mode, area=None, input_data=None, funding_context=None,
                   funding_contexts=None):
        from core.source_checkpoints import current_run_id

        captured["run_id"] = current_run_id()
        captured["input_run_id"] = (input_data or {}).get("run_id")
        return {"status": "success", "items_processed": 1, "items_saved": 1,
                "outputs": [], "errors": [], "warnings": [], "metadata": {}}

    monkeypatch.setattr(batch_runner, "run_registered_agent", fake_agent)

    report = batch_runner.execute_batch_run(
        agent_names=["lab"],
        mode="configured_scan",
        base_input_data={"analysis_mode": "collect_only", "run_id": "cycle-20990101",
                         "pipeline_run_dir": str(tmp_path)},
        execution_mode="sequential",
        dry_run=False,
        report_path=tmp_path / "workflow" / "plan.json",
    )

    assert report["status"] in {"completed", "completed_with_errors"}
    assert captured["run_id"] == "cycle-20990101", (
        "agents did not receive the run id, so their checkpoint calls would be skipped"
    )


def test_the_run_id_is_cleared_after_the_agent_finishes(monkeypatch, tmp_path):
    from core.source_checkpoints import current_agent_run_id, current_run_id

    def fake_agent(*args, **kwargs):
        return {"status": "success", "items_processed": 0, "items_saved": 0,
                "outputs": [], "errors": [], "warnings": [], "metadata": {}}

    monkeypatch.setattr(batch_runner, "run_registered_agent", fake_agent)
    batch_runner.execute_batch_run(
        agent_names=["lab"], mode="configured_scan",
        base_input_data={"analysis_mode": "collect_only", "run_id": "cycle-x",
                         "pipeline_run_dir": str(tmp_path)},
        execution_mode="sequential", dry_run=False,
        report_path=tmp_path / "workflow" / "plan2.json",
    )
    assert current_run_id() is None, "the context leaked, so later code would use a stale run id"


def test_checkpoint_paths_are_per_run_and_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("RIF_CHECKPOINT_DIR", str(tmp_path / "ckpt"))
    a = checkpoint_path("cycle-1", "lab")
    b = checkpoint_path("cycle-1", "company")
    c = checkpoint_path("cycle-2", "lab")
    assert len({a, b, c}) == 3
    assert a.parent.name == "cycle-1"
