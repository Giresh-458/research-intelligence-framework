"""The cycle runner resumes instead of restarting.

Every stage's heavy work is stubbed; these tests assert the *control flow*: that a
second slice continues where the first stopped, that a finished stage is skipped,
and that only one run id is used for the whole cycle.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from core import cycle_runner
from core.cycle import create_cycle, load_cycle


@pytest.fixture()
def stub_stages(monkeypatch, tmp_path):
    """Record what each stage was asked to do; never touch the network."""
    calls: list[tuple[str, str]] = []

    def fake_funding(cycle, **kwargs):
        calls.append(("funding", cycle_runner.cycle_run_id(cycle)))
        (cycle.root / "workflow").mkdir(parents=True, exist_ok=True)
        (cycle.root / "workflow" / "funding_contexts.json").write_text(
            json.dumps({"run_id": cycle_runner.cycle_run_id(cycle), "funding_contexts": [
                {"funding_call_id": "CALL-A"}, {"funding_call_id": "CALL-B"},
            ]}), encoding="utf-8")
        cycle.mark("funding", "done", "2 valid call(s)")
        return {"status": "ok", "calls": 2}

    def fake_collect(cycle, agent_names=None):
        chosen = agent_names or ["literature", "lab", "company"]
        calls.append(("collect", ",".join(chosen)))
        for name in chosen:
            cycle.mark_agent(name, "done", "stub")
        remaining = cycle.pending_agents(["literature", "lab", "company"])
        cycle.mark("collect", "done" if not remaining else "pending", "stub")
        return {"status": "done" if not remaining else "partial", "remaining": remaining}

    def fake_downstream(cycle, **kwargs):
        calls.append(("downstream", cycle_runner.cycle_run_id(cycle)))
        for call_id in ("CALL-A", "CALL-B"):
            cycle.mark_call(call_id, "completed")
        cycle.mark("downstream", "done", "stub")
        return {"status": "done"}

    def fake_report(cycle, **kwargs):
        calls.append(("report", cycle.cycle_id))
        cycle.mark("report", "done", "stub")
        cycle.complete("stub report")
        return {"cycle_id": cycle.cycle_id, "status": "completed"}

    monkeypatch.setattr(cycle_runner, "run_funding", fake_funding)
    monkeypatch.setattr(cycle_runner, "run_collect", fake_collect)
    monkeypatch.setattr(cycle_runner, "run_downstream", fake_downstream)
    return calls


def test_real_report_stage_closes_the_cycle(tmp_path):
    """The real report stage must finish itself, not leave the stage running."""
    from core.cycle import open_cycle

    cycle = open_cycle(tmp_path)
    for name in ("funding", "collect", "downstream"):
        cycle.mark(name, "done", "stub")
    summary = cycle_runner.run_report(cycle)

    reloaded = load_cycle(cycle.cycle_id, tmp_path)
    assert reloaded.stage_status("report") == "done"
    assert reloaded.data["status"] == "completed"
    assert reloaded.next_stage() is None
    assert summary["stages_done"] == 4
    assert (reloaded.root / "workflow" / "cycle_report.json").exists()


def test_slices_advance_one_stage_at_a_time_and_finish(stub_stages, tmp_path):
    first = cycle_runner.run_next(tmp_path)
    assert first["stage"] == "funding"
    assert first["status"] == "ok"
    second = cycle_runner.run_next(tmp_path)
    assert second["stage"] == "collect"
    assert second["stage_result"]["status"] == "done"
    third = cycle_runner.run_next(tmp_path)
    assert third["stage"] == "downstream"
    fourth = cycle_runner.run_next(tmp_path)
    assert fourth["stage"] == "report"
    assert fourth["cycle_status"] == "completed"
    assert fourth["next_stage"] is None

    cycle = load_cycle(first["cycle_id"], tmp_path)
    assert cycle.data["status"] == "completed"
    assert [stage for stage, _ in stub_stages] == ["funding", "collect", "downstream"]  # report is real


def test_completed_cycle_is_followed_by_a_new_one_immediately(stub_stages, tmp_path, monkeypatch):
    from core.cycle import load_cycle

    monkeypatch.setenv("RIF_CYCLE_COOLDOWN_MINUTES", "0")
    first = cycle_runner.run_next(tmp_path)
    for _ in range(3):
        cycle_runner.run_next(tmp_path)

    finished = load_cycle(first["cycle_id"], tmp_path)
    assert finished.data["status"] == "completed"

    # A finished cycle never blocks the next one: the next invocation starts a
    # fresh cycle instead of waiting for the old window to elapse.
    fresh = cycle_runner.run_next(tmp_path)
    assert fresh["cycle_id"] != first["cycle_id"]
    assert fresh["stage"] == "funding"

    # The finished cycle is kept for inspection, not rewritten or deleted.
    assert load_cycle(first["cycle_id"], tmp_path).data["status"] == "completed"


def test_completed_cycle_idles_for_the_cooldown(stub_stages, tmp_path, monkeypatch):
    """A short break between cycles: the next tick must not start one immediately."""
    monkeypatch.setenv("RIF_CYCLE_COOLDOWN_MINUTES", "5")

    first = cycle_runner.run_next(tmp_path)
    for _ in range(3):
        cycle_runner.run_next(tmp_path)

    during = cycle_runner.run_next(tmp_path)
    assert during["status"] == "cycle_complete"
    assert during["cycle_id"] == first["cycle_id"]


def test_finished_agents_are_skipped_on_the_next_slice(stub_stages, tmp_path, monkeypatch):
    cycle_runner.run_next(tmp_path)          # funding
    all_agents = sorted(cycle_runner.DOWNSTREAM_FUNDING_CONTEXT_AGENTS)
    # First collect slice handles only two agents, as if the day ran out.
    result = cycle_runner.run_next(tmp_path, collectors_per_slice=2)
    assert result["stage"] == "collect"
    assert stub_stages[-1] == ("collect", f"{all_agents[0]},{all_agents[1]}")

    # Second slice must only ask for agents that are still pending.
    cycle_runner.run_next(tmp_path, collectors_per_slice=2)
    assert stub_stages[-1] == ("collect", f"{all_agents[2]},{all_agents[3]}")


def test_one_run_id_for_the_whole_cycle(stub_stages, tmp_path):
    cycle_runner.run_next(tmp_path)
    cycle_runner.run_next(tmp_path)
    funding_id = stub_stages[0][1]
    downstream_id = [payload for stage, payload in stub_stages if stage == "downstream"]
    cycle_id = stub_stages[0][1].removeprefix("cycle-")
    assert funding_id == f"cycle-{cycle_id}"
    cycle_runner.run_next(tmp_path)
    assert [p for s, p in stub_stages if s == "downstream"] == [f"cycle-{cycle_id}"]


def test_restart_resumes_instead_of_creating_a_new_cycle(stub_stages, tmp_path):
    first = cycle_runner.run_next(tmp_path)
    # Simulate a process restart: a fresh call re-reads the state from disk.
    second = cycle_runner.run_next(tmp_path)
    assert second["cycle_id"] == first["cycle_id"]
    assert second["stage"] == "collect"


def test_expired_cycle_starts_a_fresh_one_and_keeps_the_old(stub_stages, tmp_path):
    first = cycle_runner.run_next(tmp_path)
    cycle = load_cycle(first["cycle_id"], tmp_path)
    cycle.data["ends_at"] = (datetime.now(UTC).replace(microsecond=0)).isoformat()
    cycle.save()

    second = cycle_runner.run_next(tmp_path)
    assert second["cycle_id"] != first["cycle_id"]
    assert load_cycle(first["cycle_id"], tmp_path) is not None  # old cycle preserved


def test_stage_not_requested_is_a_no_op(stub_stages, tmp_path):
    result = cycle_runner.run_next(tmp_path, stages=["collect"])
    assert result["status"] == "stage_not_requested"
    assert result["stage"] == "funding"
    assert stub_stages == []
