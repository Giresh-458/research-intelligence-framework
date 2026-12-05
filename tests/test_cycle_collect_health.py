"""The cycle must apply the same collection-health gate as the single-run pipeline.

Without it, a week-long run could reach the downstream stage on one agent's thin
evidence and generate proposals from almost nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import cycle_runner
from core.cycle import create_cycle


def _write_plan(root: Path, tasks: list[dict]) -> None:
    (root / "workflow").mkdir(parents=True, exist_ok=True)
    (root / "workflow" / "collect_report_20260101.json").write_text(
        json.dumps({"tasks": tasks}), encoding="utf-8")


def test_collect_blocks_downstream_when_too_few_agents_produced_evidence(tmp_path, monkeypatch):
    cycle = create_cycle(tmp_path)
    agents = sorted(cycle_runner.DOWNSTREAM_FUNDING_CONTEXT_AGENTS)
    for name in agents:
        cycle.mark_agent(name, "done", "ran")
    cycle.mark("collect", "running")

    # Only two agents produced anything; the gate requires a majority.
    tasks = [{"agent_name": name, "status": "success", "outputs_count": 1} for name in agents[:2]]
    tasks += [{"agent_name": name, "status": "error", "outputs_count": 0} for name in agents[2:]]
    _write_plan(cycle.root, tasks)

    monkeypatch.setattr(cycle_runner, "load_contexts", lambda c: [object()])
    monkeypatch.setattr(cycle_runner, "prepare_batch2_source_registry", lambda *a, **k: {})
    monkeypatch.setattr(cycle_runner, "execute_batch_run",
                        lambda **k: {"tasks": tasks})
    monkeypatch.setattr(cycle_runner, "audit_collector_artifacts",
                        lambda root, tasks, **k: (tasks, {"status": "ok"}))
    # Sources are already marked done, so re-mark them pending to force a run.
    for name in agents:
        cycle.mark_agent(name, "pending")

    result = cycle_runner.run_collect(cycle, agents)

    assert result["status"] == "unhealthy", result
    assert result["healthy"] < result["required"]
    assert cycle.stage_status("collect") == "failed"
    health = json.loads((cycle.root / "workflow" / "collect_health.json").read_text(encoding="utf-8"))
    assert health["status"] == "blocked_collection_health"


def test_retry_slice_keeps_finished_agents_directories_allowed(tmp_path, monkeypatch):
    """A later slice must not quarantine the evidence earlier slices produced."""
    cycle = create_cycle(tmp_path)
    agents = sorted(cycle_runner.DOWNSTREAM_FUNDING_CONTEXT_AGENTS)
    finished_earlier, pending = agents[0], agents[1:]
    cycle.mark("collect", "running")
    for name in agents:
        cycle.mark_agent(name, "pending")
    cycle.mark_agent(finished_earlier, "done", "ran in an earlier slice")

    captured: dict = {}

    def fake_audit(root, tasks, **kwargs):
        captured.update(kwargs)
        return tasks, {"status": "ok"}

    monkeypatch.setattr(cycle_runner, "load_contexts", lambda c: [object()])
    monkeypatch.setattr(cycle_runner, "prepare_batch2_source_registry", lambda *a, **k: {})
    monkeypatch.setattr(cycle_runner, "execute_batch_run", lambda **k: {"tasks": []})
    monkeypatch.setattr(cycle_runner, "audit_collector_artifacts", fake_audit)

    cycle_runner.run_collect(cycle, agents)

    assert captured["expected_agents"] == set(pending)
    assert finished_earlier in captured["allowed_extra_agents"]
    assert "funding" in captured["allowed_extra_agents"]


def test_each_slice_writes_its_own_collect_report(tmp_path, monkeypatch):
    """One report per slice: a day-wide name was overwritten by the next batch."""
    cycle = create_cycle(tmp_path)
    agents = sorted(cycle_runner.DOWNSTREAM_FUNDING_CONTEXT_AGENTS)
    cycle.mark("collect", "running")
    for name in agents:
        cycle.mark_agent(name, "pending")

    captured: dict = {}

    def fake_execute(**kwargs):
        captured["report_path"] = kwargs["report_path"]
        return {"tasks": []}

    monkeypatch.setattr(cycle_runner, "load_contexts", lambda c: [object()])
    monkeypatch.setattr(cycle_runner, "prepare_batch2_source_registry", lambda *a, **k: {})
    monkeypatch.setattr(cycle_runner, "execute_batch_run", fake_execute)
    monkeypatch.setattr(cycle_runner, "audit_collector_artifacts",
                        lambda root, tasks, **k: (tasks, {"status": "ok"}))

    cycle_runner.run_collect(cycle, agents)

    name = captured["report_path"].name
    assert name.startswith("collect_report_")
    assert len(name) > len("collect_report_20260101.json"), name


def test_collect_passes_when_a_majority_produced_evidence(tmp_path, monkeypatch):
    cycle = create_cycle(tmp_path)
    agents = sorted(cycle_runner.DOWNSTREAM_FUNDING_CONTEXT_AGENTS)
    cycle.mark("collect", "running")
    for name in agents:
        cycle.mark_agent(name, "pending")

    tasks = [{"agent_name": name, "status": "success", "outputs_count": 3} for name in agents]
    _write_plan(cycle.root, tasks)

    monkeypatch.setattr(cycle_runner, "load_contexts", lambda c: [object()])
    monkeypatch.setattr(cycle_runner, "prepare_batch2_source_registry", lambda *a, **k: {})
    monkeypatch.setattr(cycle_runner, "execute_batch_run", lambda **k: {"tasks": tasks})
    monkeypatch.setattr(cycle_runner, "audit_collector_artifacts",
                        lambda root, tasks, **k: (tasks, {"status": "ok"}))

    result = cycle_runner.run_collect(cycle, agents)
    assert result["status"] == "done", result
    assert result["healthy"] >= result["required"]
    assert cycle.stage_status("collect") == "done"
