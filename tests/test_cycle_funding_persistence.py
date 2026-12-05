"""Prove run_funding records the calls it returns.

A previous version wrote funding_selection.json and marked the stage done without
saving the cycle state, so the recorded calls only survived if a later write
happened. This asserts they are persisted before the stage reports success.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from core import cycle_runner
from core.cycle import create_cycle, load_cycle


class _Ctx:
    """Minimal stand-in for FundingCallContext."""

    def __init__(self, call_id):
        self.funding_call_id = call_id
        self.research_context = type("RC", (), {"research_intent": "research"})()

    def to_dict(self):
        return {"funding_call_id": self.funding_call_id}


def test_run_funding_persists_the_recorded_calls(tmp_path):
    cycle = create_cycle(tmp_path)
    call = {"call_id": "CALL-A", "title": "Demo", "deadline": "2030-01-01"}

    with patch.object(cycle_runner, "run_stage", return_value={"outputs": [call]}), \
         patch.object(cycle_runner, "get_all_open_funding_calls", return_value=([call], [])), \
         patch.object(cycle_runner, "build__selected_call_context", return_value=_Ctx("CALL-A")), \
         patch.object(cycle_runner, "_research_context_quality_reasons", return_value=[]), \
         patch.object(cycle_runner, "validate_batch1_context", return_value=[]):
        result = cycle_runner.run_funding(cycle)

    assert result["status"] == "ok"

    # The on-disk cycle state must already contain the call.
    reloaded = load_cycle(cycle.cycle_id, tmp_path)
    assert "CALL-A" in (reloaded.data.get("calls") or {}), (
        "run_funding reported success without persisting the recorded call"
    )
    assert reloaded.stage_status("funding") == "done"

    # And the handoff the collect stage reads must exist.
    handoff = json.loads((cycle.root / "workflow" / "funding_contexts.json").read_text(encoding="utf-8"))
    assert handoff["context_validation"]["validated_funding_call_ids"] == ["CALL-A"]
    assert handoff["run_id"] == cycle_runner.cycle_run_id(cycle)
