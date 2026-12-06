"""The Pipeline page's "kept N" per agent must reflect what each call kept."""
from __future__ import annotations

import json
from pathlib import Path

from core.cycle_runner import _kept_counts_for_calls
from core.pipeline_progress import ProgressWriter


def _write_kept(root: Path, call_id: str, counts: object) -> None:
    path = root / "calls" / call_id / "workflow" / "agent_kept.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(counts), encoding="utf-8")


def test_kept_counts_are_summed_across_calls(tmp_path: Path) -> None:
    _write_kept(tmp_path, "CALL-A", {"lab": 2, "opensource": 3})
    _write_kept(tmp_path, "CALL-B", {"opensource": 1, "expert": 4, "": 9})

    assert _kept_counts_for_calls(tmp_path, ["CALL-A", "CALL-B"]) == {
        "lab": 2, "opensource": 4, "expert": 4,
    }


def test_missing_or_malformed_files_are_skipped(tmp_path: Path) -> None:
    _write_kept(tmp_path, "CALL-A", {"lab": 1, "company": "x"})
    _write_kept(tmp_path, "CALL-B", ["not", "a", "dict"])
    bad = tmp_path / "calls" / "CALL-C" / "workflow" / "agent_kept.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{broken", encoding="utf-8")

    assert _kept_counts_for_calls(tmp_path, ["CALL-A", "CALL-B", "CALL-C", "CALL-D"]) == {"lab": 1}


def test_kept_counts_reach_the_progress_file(tmp_path: Path) -> None:
    workflow = tmp_path / "workflow"
    first = ProgressWriter("cycle-test", workflow, snapshot_dir=None, heartbeat_interval=0)
    first.agent("lab", "done", sources_done=8, sources_total=8)
    first.finish("completed")

    _write_kept(tmp_path, "CALL-A", {"lab": 2})
    later = ProgressWriter("cycle-test", workflow, snapshot_dir=None, heartbeat_interval=0)
    for agent_name, kept in _kept_counts_for_calls(tmp_path, ["CALL-A"]).items():
        later.set_agent_kept(agent_name, kept)
    later.finish("completed")

    data = json.loads((workflow / "pipeline_progress.json").read_text(encoding="utf-8"))
    lab = next(agent for agent in data["agents"] if agent["name"] == "lab")
    assert lab["kept"] == 2
    assert lab["status"] == "done" and lab["sources_done"] == 8
