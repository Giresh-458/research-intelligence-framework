"""RIF_CYCLE_FORCE_REFRESH makes every cycle refetch every source.

Sources are fetched weekly or monthly, and a cycle only shows the evidence it
fetched itself. The cloud runner completes one cycle per day, so without the flag
every cycle after the first skips most sources and shows almost no findings.
Without the flag the schedules stay in force (lab-server behaviour).
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from core import cycle_runner
from core.cycle import create_cycle


@pytest.mark.parametrize("value, expected", [
    (None, False), ("", False), ("0", False), ("1", True), ("true", True), ("ON", True),
])
def test_flag_parsing(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("RIF_CYCLE_FORCE_REFRESH", raising=False)
    else:
        monkeypatch.setenv("RIF_CYCLE_FORCE_REFRESH", value)
    assert cycle_runner.force_refresh_each_cycle() is expected


def _collect_force_refresh(tmp_path, monkeypatch) -> bool:
    cycle = create_cycle(tmp_path)
    agents = sorted(cycle_runner.DOWNSTREAM_FUNDING_CONTEXT_AGENTS)
    cycle.mark("collect", "running")
    for name in agents:
        cycle.mark_agent(name, "pending")
    captured: dict = {}

    def fake_batch_run(**kwargs):
        captured.update(kwargs["base_input_data"])
        return {"tasks": []}

    monkeypatch.setattr(cycle_runner, "load_contexts", lambda c: [object()])
    monkeypatch.setattr(cycle_runner, "prepare_batch2_source_registry", lambda *a, **k: {})
    monkeypatch.setattr(cycle_runner, "execute_batch_run", fake_batch_run)
    monkeypatch.setattr(cycle_runner, "audit_collector_artifacts",
                        lambda root, tasks, **k: (tasks, {"status": "ok"}))
    cycle_runner.run_collect(cycle, agents)
    return captured["force_refresh"]


def test_collect_follows_schedules_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("RIF_CYCLE_FORCE_REFRESH", raising=False)
    assert _collect_force_refresh(tmp_path, monkeypatch) is False


def test_collect_refetches_everything_with_the_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("RIF_CYCLE_FORCE_REFRESH", "1")
    assert _collect_force_refresh(tmp_path, monkeypatch) is True


@pytest.mark.parametrize("flag, expected", [(None, False), ("1", True)])
def test_funding_honours_the_flag(tmp_path, monkeypatch, flag, expected):
    if flag is None:
        monkeypatch.delenv("RIF_CYCLE_FORCE_REFRESH", raising=False)
    else:
        monkeypatch.setenv("RIF_CYCLE_FORCE_REFRESH", flag)
    cycle = create_cycle(tmp_path)
    with patch.object(cycle_runner, "run_stage", return_value={"outputs": []}) as stage:
        cycle_runner.run_funding(cycle)
    payload = stage.call_args.args[3]
    assert payload["force_refresh"] is expected
