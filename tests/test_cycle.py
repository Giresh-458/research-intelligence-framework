from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from core import cycle as cycle_module
from core.cycle import (
    CYCLE_DAYS,
    STAGE_ORDER,
    create_cycle,
    cycle_summary,
    delete_cycle,
    list_cycles,
    load_cycle,
    open_cycle,
    prune_report,
)


def test_new_cycle_starts_running_with_all_stages_pending(tmp_path):
    # Start from "now": the cycle day is computed from the start timestamp, so a
    # hardcoded date silently turns into day 7 once that date is a week old.
    started = datetime.now(UTC)
    cycle = create_cycle(tmp_path, started_at=started)
    assert cycle.cycle_id == started.strftime("%Y%m%d")
    assert cycle.data["status"] == "running"
    assert cycle.day == 1
    assert not cycle.expired
    assert all(cycle.stage_status(name) == "pending" for name in STAGE_ORDER)
    assert cycle.next_stage() == "funding"
    saved = json.loads((cycle.root / "workflow" / "cycle_state.json").read_text(encoding="utf-8"))
    assert saved["cycle_id"] == started.strftime("%Y%m%d")


def test_cycle_day_advances_and_expires_after_seven_days(tmp_path):
    start = datetime.now(UTC) - timedelta(days=3, hours=1)
    cycle = create_cycle(tmp_path, started_at=start)
    assert cycle.day == 4
    assert not cycle.expired

    old = create_cycle(tmp_path, started_at=datetime.now(UTC) - timedelta(days=CYCLE_DAYS + 1))
    assert old.expired


def test_day_is_clamped_to_the_cycle_length(tmp_path):
    cycle = create_cycle(tmp_path, started_at=datetime.now(UTC) - timedelta(days=30))
    assert cycle.day == CYCLE_DAYS


def test_stage_progression_and_next_stage(tmp_path):
    cycle = create_cycle(tmp_path)
    cycle.mark("funding", "running")
    cycle.mark("funding", "done", "2 calls")
    assert cycle.stage_status("funding") == "done"
    assert cycle.stage("funding")["attempts"] == 1
    assert cycle.next_stage() == "collect"
    cycle.mark("collect", "skipped", "nothing to collect")
    assert cycle.next_stage() == "downstream"


def test_pending_agents_skips_finished_ones(tmp_path):
    cycle = create_cycle(tmp_path)
    agents = ["literature", "lab", "company"]
    assert cycle.pending_agents(agents) == agents
    cycle.mark_agent("lab", "done", "ok")
    # A failed agent is retried (a network error must not drop it for the week),
    # while a finished one is not.
    cycle.mark_agent("company", "failed", "timeout")
    assert cycle.pending_agents(agents) == ["literature", "company"]


def test_a_failed_agent_is_retried_then_given_up(tmp_path):
    from core.cycle import MAX_AGENT_ATTEMPTS

    cycle = create_cycle(tmp_path)
    agents = ["lab"]
    for attempt in range(1, MAX_AGENT_ATTEMPTS):
        cycle.mark_agent("lab", "failed", "timeout")
        assert cycle.pending_agents(agents) == ["lab"], f"attempt {attempt} should retry"
        assert not cycle.agent_given_up("lab")
    cycle.mark_agent("lab", "failed", "timeout")
    assert cycle.agent_given_up("lab")
    assert cycle.pending_agents(agents) == [], "it must stop retrying at the cap"


def test_a_successful_retry_clears_the_failure(tmp_path):
    cycle = create_cycle(tmp_path)
    cycle.mark_agent("lab", "failed", "timeout")
    cycle.mark_agent("lab", "done", "ok")
    assert cycle.pending_agents(["lab"]) == []
    assert not cycle.agent_given_up("lab")


def test_pending_calls_respects_terminal_statuses(tmp_path):
    cycle = create_cycle(tmp_path)
    cycle.mark_call("CALL-A", "completed")
    cycle.mark_call("CALL-B", "no_relevant_evidence")
    cycle.mark_call("CALL-C", "pending")
    assert cycle.pending_calls(["CALL-A", "CALL-B", "CALL-C"]) == ["CALL-C"]


def test_open_cycle_resumes_then_starts_a_new_one_after_expiry(tmp_path):
    first = create_cycle(tmp_path, started_at=datetime.now(UTC) - timedelta(days=1))
    assert open_cycle(tmp_path).cycle_id == first.cycle_id

    # Same id but an expired window -> a new cycle, the old one untouched.
    first.data["ends_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    first.save()
    second = open_cycle(tmp_path)
    assert second.cycle_id != first.cycle_id
    assert load_cycle(first.cycle_id, tmp_path) is not None


def test_expired_unfinished_cycle_is_marked_abandoned_not_left_running(tmp_path):
    stale = create_cycle(tmp_path, started_at=datetime.now(UTC) - timedelta(days=9))
    stale.mark("funding", "done")
    stale.mark("collect", "pending", "still going")

    fresh = open_cycle(tmp_path)
    assert fresh.cycle_id != stale.cycle_id

    reloaded = load_cycle(stale.cycle_id, tmp_path)
    assert reloaded is not None, "an abandoned cycle must be kept, never deleted"
    assert reloaded.data["status"] == "abandoned"
    assert reloaded.data.get("detail")


def test_list_cycles_returns_newest_first(tmp_path):
    older = create_cycle(tmp_path, started_at=datetime(2026, 1, 1, tzinfo=UTC))
    newer = create_cycle(tmp_path, started_at=datetime(2026, 6, 1, tzinfo=UTC))
    assert [c.cycle_id for c in list_cycles(tmp_path)][:2] == [newer.cycle_id, older.cycle_id]


def test_prune_only_reports_cycles_whose_calls_all_closed(tmp_path):
    closed = create_cycle(tmp_path, started_at=datetime(2026, 1, 1, tzinfo=UTC))
    closed.mark_call("CALL-A", "completed")
    closed.data["calls"]["CALL-A"]["call_closed"] = True
    closed.complete("done")

    still_open = create_cycle(tmp_path, started_at=datetime(2026, 2, 1, tzinfo=UTC))
    still_open.mark_call("CALL-B", "completed")
    still_open.complete("done")

    report = prune_report(tmp_path)
    assert [entry["cycle_id"] for entry in report["prunable"]] == [closed.cycle_id]
    assert [entry["cycle_id"] for entry in report["keep"]] == [still_open.cycle_id]
    # Reporting never deletes anything.
    assert (closed.root / "workflow" / "cycle_state.json").exists()


def test_delete_cycle_removes_only_that_cycle(tmp_path):
    first = create_cycle(tmp_path, started_at=datetime(2026, 1, 1, tzinfo=UTC))
    second = create_cycle(tmp_path, started_at=datetime(2026, 2, 1, tzinfo=UTC))
    delete_cycle(first.cycle_id, tmp_path)
    assert not first.root.exists()
    assert second.root.exists()


def test_cycle_summary_counts_progress(tmp_path):
    cycle = create_cycle(tmp_path)
    cycle.mark("funding", "done")
    cycle.mark("collect", "done")
    cycle.mark_agent("lab", "done")
    cycle.mark_agent("company", "failed")
    cycle.mark_call("CALL-A", "completed")
    cycle.mark_call("CALL-B", "pending")
    summary = cycle_summary(cycle)
    assert summary["stages_done"] == 2
    assert summary["agents_done"] == 1
    assert summary["calls_completed"] == 1
    assert summary["cycle_id"] == cycle.cycle_id


def test_corrupt_state_is_treated_as_missing(tmp_path):
    root = cycle_module.cycle_path("20260101", tmp_path)
    (root / "workflow").mkdir(parents=True)
    (root / "workflow" / "cycle_state.json").write_text("{not json", encoding="utf-8")
    assert load_cycle("20260101", tmp_path) is None


def test_stage_day_windows_match_the_spec():
    assert cycle_module.STAGE_DAYS["funding"] == (1, 2)
    assert cycle_module.STAGE_DAYS["collect"] == (3, 6)
    assert cycle_module.STAGE_DAYS["downstream"] == (7, 7)
    assert cycle_module.STAGE_DAYS["report"] == (7, 7)
