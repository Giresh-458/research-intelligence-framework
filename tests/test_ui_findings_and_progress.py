"""Three flaws seen on the hosted UI: a printed "None", a repeated paper, stale progress text."""
from __future__ import annotations

import ast
import json
from pathlib import Path

from core.call_findings import collect_call_findings
from core.cycle_runner import _mark_downstream_stages
from core.pipeline_progress import ProgressWriter

ROOT = Path(__file__).resolve().parent.parent


def _findings(tmp_path: Path, records: list[dict]) -> list[dict]:
    path = tmp_path / "call" / "normalized" / "records.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(records), encoding="utf-8")
    return collect_call_findings(tmp_path, tmp_path / "call")["agents"]["literature"]["relevant"]


def _record(title: str, doi: str, snippet: str) -> dict:
    return {"agent_name": "literature", "title": title,
            "source_url": f"https://doi.org/{doi}", "evidence_snippets": [snippet]}


def test_same_paper_under_two_dois_is_listed_once(tmp_path: Path) -> None:
    items = _findings(tmp_path, [
        _record("Advancing Blockchain Security", "10.2139/ssrn.1", "Formal verification helps."),
        _record("Advancing  blockchain security", "10.2139/ssrn.2", "Formal verification helps."),
    ])
    assert [item["url"] for item in items] == ["https://doi.org/10.2139/ssrn.1"]


def test_same_title_with_different_text_is_kept(tmp_path: Path) -> None:
    items = _findings(tmp_path, [
        _record("Editorial", "10.1/a", "About formal verification."),
        _record("Editorial", "10.1/b", "About consensus protocols."),
    ])
    assert len(items) == 2


def test_finished_downstream_stage_drops_the_pending_message(tmp_path: Path) -> None:
    progress = ProgressWriter("cycle-test", tmp_path, snapshot_dir=None, heartbeat_interval=0)
    progress.stage("relevance_gate", "running", detail="1 call(s) pending")
    _mark_downstream_stages(progress, 1, 0)
    progress.finish("completed")

    data = json.loads((tmp_path / "pipeline_progress.json").read_text(encoding="utf-8"))
    gate = next(stage for stage in data["stages"] if stage["id"] == "relevance_gate")
    assert gate["status"] == "done"
    assert gate["detail"] == "1 call(s) processed"


def test_ui_has_no_bare_conditional_expressions() -> None:
    """Streamlit prints the value of a bare expression, so `a() if x else b()` shows None."""
    tree = ast.parse((ROOT / "ui" / "streamlit_app.py").read_text(encoding="utf-8"))
    offenders = [node.lineno for node in ast.walk(tree)
                 if isinstance(node, ast.Expr) and isinstance(node.value, ast.IfExp)]
    assert offenders == []
