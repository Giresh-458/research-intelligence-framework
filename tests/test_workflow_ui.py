from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from core.pipeline_progress import AGENTS, STAGES


def _ui_module():
    spec = importlib.util.spec_from_file_location("rif_ui_workflow", "ui/streamlit_app.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _document(status="running", *, age_seconds=5, stopped_at=None, stages=None, agents=None):
    now = datetime.now(UTC)
    stamp = (now - timedelta(seconds=age_seconds)).isoformat()
    stage_rows = []
    for stage_id, label in STAGES:
        stage_rows.append({
            "id": stage_id, "label": label, "status": "pending",
            "started_at": None, "ended_at": None, "detail": "",
        })
    for stage_id, values in (stages or {}).items():
        for row in stage_rows:
            if row["id"] == stage_id:
                row.update(values)
    agent_rows = []
    for name, label in AGENTS:
        agent_rows.append({
            "name": name, "label": label, "status": "pending",
            "sources_done": 0, "sources_total": 0, "kept": 0, "reason": "",
        })
    for name, values in (agents or {}).items():
        for row in agent_rows:
            if row["name"] == name:
                row.update(values)
    return {
        "run_id": "20261123-070000", "status": status,
        "started_at": stamp, "updated_at": stamp, "ended_at": None,
        "stopped_at": stopped_at, "detail": "",
        "stages": stage_rows, "agents": agent_rows,
    }


def test_running_flow_highlights_current_nodes():
    module = _ui_module()
    data = _document(
        stages={
            "funding": {"status": "done", "started_at": "2026-11-23T07:00:00+00:00",
                        "ended_at": "2026-11-23T07:21:14+00:00", "detail": "21 records"},
            "call_gate": {"status": "done", "detail": "1 valid call"},
            "collection": {"status": "running", "detail": "4/11 agents finished"},
        },
        agents={
            "literature": {"status": "done", "sources_done": 9, "sources_total": 12, "kept": 4},
            "lab": {"status": "running", "sources_done": 3, "sources_total": 12},
        },
    )
    markup = module._workflow_html(data)
    assert "rif-flow" in markup
    assert "rif-running" in markup
    assert "rif-done" in markup
    assert "21m 14s" in markup
    assert "Labs" in markup
    assert "4/11 agents finished" in markup
    assert "kept 4" in markup
    assert "3/12 sources" in markup


def test_completed_flow_is_all_green():
    module = _ui_module()
    data = _document(
        status="completed",
        stages={
            "funding": {"status": "done"}, "call_gate": {"status": "done"},
            "collection": {"status": "done", "detail": "9/11 agents produced evidence"},
            "relevance_gate": {"status": "done", "detail": "9 accepted / 69 rejected"},
            "synthesis": {"status": "done"}, "ideas": {"status": "done"},
            "proposals": {"status": "done", "detail": "1 proposal(s)"},
        },
        agents={name: {"status": "done"} for name, _ in AGENTS},
    )
    markup = module._workflow_html(data)
    assert "rif-running" not in markup
    assert "rif-failed" not in markup
    assert "9 accepted / 69 rejected" in markup
    assert "1 proposal(s)" in markup


def test_failed_stage_is_red_with_reason():
    module = _ui_module()
    data = _document(
        status="failed",
        stages={
            "funding": {"status": "failed", "detail": "no funding opportunities discovered"},
            "call_gate": {"status": "pending"}, "collection": {"status": "skipped"},
        },
    )
    markup = module._workflow_html(data)
    assert "rif-failed" in markup
    assert "no funding opportunities discovered" in markup


def test_no_call_stops_at_gate_without_agent_nodes():
    module = _ui_module()
    data = _document(
        status="completed",
        stopped_at="call_gate",
        stages={
            "funding": {"status": "done"}, "call_gate": {"status": "done", "detail": "no valid open call (33 rejected)"},
            "collection": {"status": "skipped"}, "relevance_gate": {"status": "skipped"},
            "synthesis": {"status": "skipped"}, "ideas": {"status": "skipped"},
            "proposals": {"status": "skipped"},
        },
    )
    markup = module._workflow_html(data)
    assert "No valid call — stopped" in markup
    assert "Collector agents" not in markup
    assert "rif-skipped" in markup


def test_stale_running_run_is_not_animated():
    module = _ui_module()
    data = _document(age_seconds=3600, stages={"funding": {"status": "running"}})
    markup = module._workflow_html(data)
    assert "no active run" in markup
    assert "rif-running" not in markup
    assert "rif-pending" in markup


def test_missing_or_invalid_document_renders_nothing():
    module = _ui_module()
    assert module._workflow_html(None) == ""
    assert module._workflow_html({}) == ""
    assert module._workflow_html({"stages": "bad"}) == ""


def test_app_renders_with_synthetic_latest_run():
    from streamlit.testing.v1 import AppTest

    project_root = Path(__file__).resolve().parent.parent
    app_path = project_root / "ui" / "streamlit_app.py"
    run_root = project_root / "outputs" / "pipeline_run" / "20991231-235959-000000-uiworkflowtest"
    workflow = run_root / "workflow"
    workflow.mkdir(parents=True, exist_ok=True)
    progress_path = workflow / "pipeline_progress.json"

    def render() -> AppTest:
        app = AppTest.from_file(app_path, default_timeout=180).run()
        assert not app.exception, [exception.value for exception in app.exception]
        app.radio[0].set_value("Pipeline").run()
        assert not app.exception, [exception.value for exception in app.exception]
        return app

    try:
        # No progress file: page renders, no diagram.
        app = render()
        assert not any('class="rif-flow"' in str(m.value) for m in app.markdown)

        # Running.
        progress_path.write_text(json.dumps(_document(
            stages={
                "funding": {"status": "done", "detail": "21 records"},
                "call_gate": {"status": "done", "detail": "1 valid call"},
                "collection": {"status": "running"},
            },
            agents={
                "literature": {"status": "done", "sources_done": 12, "sources_total": 12, "kept": 4},
                "lab": {"status": "running", "sources_done": 3, "sources_total": 12},
            },
        )), encoding="utf-8")
        app = render()
        assert any(
            'class="rif-flow"' in str(m.value) and "rif-node rif-running" in str(m.value)
            for m in app.markdown
        )

        # Completed.
        progress_path.write_text(json.dumps(_document(
            status="completed",
            stages={
                "funding": {"status": "done"}, "call_gate": {"status": "done"},
                "collection": {"status": "done"}, "relevance_gate": {"status": "done"},
                "synthesis": {"status": "done"}, "ideas": {"status": "done"},
                "proposals": {"status": "done", "detail": "1 proposal(s)"},
            },
            agents={name: {"status": "done"} for name, _ in AGENTS},
        )), encoding="utf-8")
        app = render()
        assert any(
            'class="rif-flow"' in str(m.value) and "1 proposal(s)" in str(m.value)
            for m in app.markdown
        )

        # Failed.
        progress_path.write_text(json.dumps(_document(
            status="failed",
            stages={
                "funding": {"status": "failed", "detail": "no funding opportunities discovered"},
                "call_gate": {"status": "pending"}, "collection": {"status": "skipped"},
            },
        )), encoding="utf-8")
        app = render()
        assert any(
            'class="rif-flow"' in str(m.value) and "rif-node rif-failed" in str(m.value)
            for m in app.markdown
        )

        # No valid call: flow stops at the gate, never shows agent nodes.
        progress_path.write_text(json.dumps(_document(
            status="completed", stopped_at="call_gate",
            stages={
                "funding": {"status": "done"},
                "call_gate": {"status": "done", "detail": "no valid open call (33 rejected)"},
                "collection": {"status": "skipped"}, "relevance_gate": {"status": "skipped"},
                "synthesis": {"status": "skipped"}, "ideas": {"status": "skipped"},
                "proposals": {"status": "skipped"},
            },
        )), encoding="utf-8")
        app = render()
        assert any(
            'class="rif-flow"' in str(m.value)
            and "No valid call — stopped" in str(m.value)
            and "Collector agents" not in str(m.value)
            for m in app.markdown
        )
    finally:
        for path in sorted(run_root.rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        run_root.rmdir()
