from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from core.pipeline_progress import (
    AGENTS,
    PROGRESS_FILENAME,
    STAGES,
    ProgressWriter,
    load_progress,
    stage_elapsed,
)


def test_writer_initial_document(tmp_path):
    progress = ProgressWriter("run-1", tmp_path, min_interval=0)
    payload = json.loads((tmp_path / PROGRESS_FILENAME).read_text(encoding="utf-8"))

    assert payload["run_id"] == "run-1"
    assert payload["status"] == "running"
    assert [stage["id"] for stage in payload["stages"]] == [stage_id for stage_id, _ in STAGES]
    assert all(stage["status"] == "pending" for stage in payload["stages"])
    assert [agent["name"] for agent in payload["agents"]] == [name for name, _ in AGENTS]
    assert len(payload["agents"]) == 11
    assert all(agent["status"] == "pending" for agent in payload["agents"])
    assert load_progress(tmp_path) == payload
    progress.finish("completed")


def test_stage_and_agent_transitions(tmp_path):
    progress = ProgressWriter("run-2", tmp_path, min_interval=0)
    progress.set_agent_total("literature", 12)
    progress.stage("funding", "running", detail="scanning")
    progress.stage("funding", "done", detail="21 records")
    progress.agent("literature", "running")
    progress.agent("literature", "done", sources_done=9, kept=4)
    progress.agent("lab", "failed", reason="timeout")
    progress.stage("call_gate", "done", detail="1 valid call")
    progress.finish("completed", detail="1 call, 1 proposal")

    payload = load_progress(tmp_path)
    assert payload is not None
    stages = {stage["id"]: stage for stage in payload["stages"]}
    assert stages["funding"]["status"] == "done"
    assert stages["funding"]["detail"] == "21 records"
    assert stages["funding"]["started_at"] and stages["funding"]["ended_at"]
    assert stages["collection"]["status"] == "pending"
    assert payload["status"] == "completed"
    assert payload["ended_at"]
    assert payload["detail"] == "1 call, 1 proposal"

    agents = {agent["name"]: agent for agent in payload["agents"]}
    assert agents["literature"]["status"] == "done"
    assert agents["literature"]["sources_done"] == 9
    assert agents["literature"]["sources_total"] == 12
    assert agents["literature"]["kept"] == 4
    assert agents["lab"]["status"] == "failed"
    assert agents["lab"]["reason"] == "timeout"


def test_agent_updates_are_throttled_but_terminal_states_write(tmp_path):
    progress = ProgressWriter("run-3", tmp_path, min_interval=3600)
    path = tmp_path / PROGRESS_FILENAME
    first = json.loads(path.read_text(encoding="utf-8"))

    progress.agent("literature", "running")
    throttled = json.loads(path.read_text(encoding="utf-8"))
    assert throttled == first

    progress.agent("literature", "done", kept=2)
    terminal = json.loads(path.read_text(encoding="utf-8"))
    agents = {agent["name"]: agent for agent in terminal["agents"]}
    assert agents["literature"]["status"] == "done"
    assert agents["literature"]["kept"] == 2


def test_skipped_after_marks_only_later_pending_stages(tmp_path):
    progress = ProgressWriter("run-4", tmp_path, min_interval=0)
    progress.stage("funding", "done")
    progress.stage("call_gate", "done", detail="no valid open call")
    progress.stopped("call_gate", "no valid open call")
    progress.skipped_after("call_gate")
    progress.finish("completed")

    payload = load_progress(tmp_path)
    stages = {stage["id"]: stage for stage in payload["stages"]}
    assert stages["funding"]["status"] == "done"
    assert stages["call_gate"]["status"] == "done"
    assert all(
        stages[stage_id]["status"] == "skipped"
        for stage_id in ("collection", "relevance_gate", "synthesis", "ideas", "proposals")
    )
    assert payload["stopped_at"] == "call_gate"


def test_finish_converts_running_stage_and_failure_state(tmp_path):
    progress = ProgressWriter("run-5", tmp_path, min_interval=0)
    progress.stage("funding", "running")
    progress.finish("failed", detail="source outage")

    payload = load_progress(tmp_path)
    stages = {stage["id"]: stage for stage in payload["stages"]}
    assert payload["status"] == "failed"
    assert stages["funding"]["status"] == "failed"
    assert stages["funding"]["ended_at"]


def test_snapshot_mirror(tmp_path):
    workflow = tmp_path / "run" / "workflow"
    snapshot = tmp_path / "snapshot" / "workflow"
    snapshot.mkdir(parents=True)
    progress = ProgressWriter("run-6", workflow, min_interval=0, snapshot_dir=snapshot)
    progress.stage("funding", "done", detail="3 records")

    mirror = snapshot / PROGRESS_FILENAME
    assert mirror.is_file()
    mirrored = json.loads(mirror.read_text(encoding="utf-8"))
    assert mirrored["stages"][0]["detail"] == "3 records"
    assert load_progress(workflow) == mirrored


def test_heartbeat_keeps_updated_at_fresh(tmp_path):
    import time

    progress = ProgressWriter("run-7", tmp_path, min_interval=0, heartbeat_interval=0.05)
    first = json.loads((tmp_path / PROGRESS_FILENAME).read_text(encoding="utf-8"))["updated_at"]
    progress.stage("funding", "running")
    time.sleep(0.2)
    during = json.loads((tmp_path / PROGRESS_FILENAME).read_text(encoding="utf-8"))["updated_at"]
    assert during != first

    progress.finish("completed")
    stopped = json.loads((tmp_path / PROGRESS_FILENAME).read_text(encoding="utf-8"))["updated_at"]
    time.sleep(0.2)
    after = json.loads((tmp_path / PROGRESS_FILENAME).read_text(encoding="utf-8"))["updated_at"]
    assert after == stopped


def test_load_progress_defensive(tmp_path):
    assert load_progress(tmp_path) is None
    (tmp_path / PROGRESS_FILENAME).write_text("{not json", encoding="utf-8")
    assert load_progress(tmp_path) is None
    (tmp_path / PROGRESS_FILENAME).write_text('{"stages": "no"}', encoding="utf-8")
    assert load_progress(tmp_path) is None


def test_stage_elapsed():
    start = datetime(2026, 11, 23, 7, 0, tzinfo=UTC)
    end = start + timedelta(minutes=2, seconds=30)
    assert stage_elapsed({"started_at": start.isoformat(), "ended_at": end.isoformat()}) == 150.0
    assert stage_elapsed({"started_at": None, "ended_at": end.isoformat()}) is None
    assert stage_elapsed({"started_at": "bad", "ended_at": "worse"}) is None
