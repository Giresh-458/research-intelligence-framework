from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core import source_checkpoints as cp


@dataclasses.dataclass(slots=True)
class Document:
    title: str
    url: str
    content: str


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("RIF_CHECKPOINT_DIR", str(tmp_path / "checkpoints"))
    return tmp_path


def test_finished_source_is_resumed_not_recollected():
    doc = Document("A", "https://x.org/a", "body")
    assert cp.resume("run-1", "lab", "https://x.org/a", Document) is None
    cp.record("run-1", "lab", "https://x.org/a", [doc])
    restored = cp.resume("run-1", "lab", "https://x.org/a", Document)
    assert restored == [doc]
    assert isinstance(restored[0], Document)


def test_unrecorded_source_is_collected():
    cp.record("run-1", "lab", "https://x.org/a", [Document("A", "https://x.org/a", "b")])
    assert cp.resume("run-1", "lab", "https://x.org/other", Document) is None


def test_failed_source_is_retried_not_resumed():
    cp.mark_failed("run-1", "lab", "https://x.org/a", "socket timeout")
    assert cp.resume("run-1", "lab", "https://x.org/a", Document) is None


def test_recorded_empty_result_counts_as_done():
    """A source that was crawled and had nothing to keep must not be re-crawled."""
    cp.record("run-1", "lab", "https://x.org/a", [], detail="not relevant")
    assert cp.resume("run-1", "lab", "https://x.org/a", Document) == []


def test_checkpoints_are_per_run_and_per_agent():
    cp.record("run-1", "lab", "https://x.org/a", [Document("A", "u", "c")])
    assert cp.resume("run-2", "lab", "https://x.org/a", Document) is None
    assert cp.resume("run-1", "company", "https://x.org/a", Document) is None


def test_a_changed_document_schema_forces_recollection():
    cp.record("run-1", "lab", "https://x.org/a", [{"title": "A", "url": "u", "content": "c", "extra": 1}])

    @dataclasses.dataclass(slots=True)
    class Narrower:
        title: str
        url: str

    assert cp.resume("run-1", "lab", "https://x.org/a", Narrower) is None


def test_stale_checkpoint_is_ignored_and_restarted():
    doc = Document("A", "https://x.org/a", "b")
    cp.record("run-1", "lab", "https://x.org/a", [doc])
    path = cp.checkpoint_path("run-1", "lab")
    import json

    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["started_at"] = (datetime.now(UTC) - timedelta(days=9)).isoformat()
    path.write_text(json.dumps(payload), encoding="utf-8")

    assert cp.is_expired("run-1", "lab") is True
    assert cp.resume("run-1", "lab", "https://x.org/a", Document) is None
    # Recording again starts a fresh checkpoint instead of extending the stale one.
    cp.record("run-1", "lab", "https://x.org/b", [Document("B", "u", "c")])
    assert cp.is_expired("run-1", "lab") is False
    assert cp.resume("run-1", "lab", "https://x.org/b", Document) is not None


def test_corrupt_checkpoint_never_raises():
    path = cp.checkpoint_path("run-1", "lab")
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert cp.resume("run-1", "lab", "https://x.org/a", Document) is None
    cp.record("run-1", "lab", "https://x.org/a", [Document("A", "u", "c")])
    assert cp.resume("run-1", "lab", "https://x.org/a", Document) is not None


def test_oversized_documents_are_not_checkpointed():
    """A huge document is re-collected rather than carried in every resume."""
    from core import source_checkpoints as module

    original = module.MAX_RECORD_BYTES
    module.MAX_RECORD_BYTES = 200
    try:
        cp.record("run-1", "lab", "https://x.org/big", [Document("A", "u", "x" * 1000)])
        assert cp.resume("run-1", "lab", "https://x.org/big", Document) is None
    finally:
        module.MAX_RECORD_BYTES = original


def test_summary_and_clear():
    cp.record("run-1", "lab", "https://x.org/a", [Document("A", "u", "c")])
    cp.mark_failed("run-1", "lab", "https://x.org/b", "timeout")
    stats = cp.summary("run-1", "lab")
    assert stats["done"] == 1 and stats["failed"] == 1
    assert cp.clear("run-1", "lab") == 1
    assert cp.summary("run-1", "lab")["done"] == 0


def test_run_id_context_is_used_by_agents():
    cp.current_agent_run_id.set("ctx-run")
    try:
        assert cp.current_run_id() == "ctx-run"
        assert cp.current_run_id("fallback") == "ctx-run"
    finally:
        cp.current_agent_run_id.set(None)
    assert cp.current_run_id() is None
    assert cp.current_run_id("fallback") == "fallback"


def test_resume_round_trips_every_real_document_type():
    """The agents' own dataclasses must survive a save/load cycle."""
    import importlib

    cases = {
        "company_agent": "CompanyDocument",
        "lab_agent": "LabDocument",
        "failure_agent": "FailureDocument",
        "investment_agent": "InvestmentDocument",
        "expert_agent": "ExpertDocument",
        "practitioner_agent": "PractitionerDocument",
        "data_availability_agent": "DataDocument",
        "regulation_agent": "RegulationDocument",
        "opensource_agent": "OpenSourceDocument",
        "hackathon_agent": "HackathonDocument",
    }
    for module_name, class_name in cases.items():
        module = importlib.import_module(f"agents.{module_name}")
        cls = getattr(module, class_name)
        fields = {field.name: "" for field in dataclasses.fields(cls)}
        document = cls(**fields)
        cp.record("schema-run", module_name, f"https://x.org/{module_name}", [document])
        restored = cp.resume("schema-run", module_name, f"https://x.org/{module_name}", cls)
        assert restored is not None, f"{class_name} was not resumable"
        assert isinstance(restored[0], cls)
        assert dataclasses.asdict(restored[0]) == dataclasses.asdict(document)
