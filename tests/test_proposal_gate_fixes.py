import pytest
from agents.proposal_agent import build_manual_payload, _proposal_gate

def test_build_manual_payload_no_nameerror():
    # Should not raise NameError due to undefined 'record'
    payload = build_manual_payload(text="Some text", title="Some Title", source="Manual", area="DePIN")
    assert payload["funding_alignment"].startswith("Funding alignment must be established")
    
def test_proposal_gate_rejects_unvalidated_novelty():
    record = {
        "validation": {
            "novelty_status": "NO_RESULT"
        }
    }
    class MockFundingContext:
        pass
    
    passed, reason = _proposal_gate(record, MockFundingContext())
    assert not passed
    assert reason["reason"] == "external novelty validation is not complete"
    
def test_proposal_gate_rejects_overlap():
    record = {
        "validation": {
            "novelty_status": "externally_validated",
            "novelty_search": {
                "novelty_status": "OVERLAP_FOUND"
            }
        }
    }
    class MockFundingContext:
        pass
    
    passed, reason = _proposal_gate(record, MockFundingContext())
    assert not passed
    assert reason["reason"] == "external search found overlap"


def _passing_novelty_record(**validation):
    base = {"novelty_status": "external_search_completed", "novelty_search": {"novelty_status": "NO_OVERLAP_IN_SEARCH"}}
    base.update(validation)
    return {"title": "Idea", "problem": "Restoration efforts face limited scalability and uncertain outcomes.", "validation": base}


def test_proposal_gate_rejects_idea_that_failed_its_own_checks():
    """Regression: ideas with no gap and no measurable experiment became proposals."""
    record = _passing_novelty_record(
        ready_for_proposal=False,
        checks={"problem_present": True, "gap_present": False, "measurable_experiment": False},
    )
    passed, info = _proposal_gate(record, object())
    assert not passed
    assert "not proposal-ready" in info["reason"]
    assert "gap_present" in info["reason"] and "measurable_experiment" in info["reason"]


def test_proposal_gate_fails_closed_when_llm_unavailable(monkeypatch):
    """Regression: an LLM error used to approve every candidate."""
    from types import SimpleNamespace
    import agents.proposal_agent as pa

    monkeypatch.setattr(pa, "mission_relevance", lambda *a, **k: {"passed": True, "score": 0.9})

    def boom(prompt):
        raise RuntimeError("Unable to connect to Ollama")

    monkeypatch.setattr("core.llm_provider.generate", boom)
    ctx = SimpleNamespace(call_title="Call", deliverables="Deliverables")
    passed, info = _proposal_gate(_passing_novelty_record(ready_for_proposal=True), ctx)
    assert not passed
    assert "could not run" in info["reason"]


def test_proposal_gate_fails_closed_on_non_json_llm_reply(monkeypatch):
    from types import SimpleNamespace
    import agents.proposal_agent as pa

    monkeypatch.setattr(pa, "mission_relevance", lambda *a, **k: {"passed": True, "score": 0.9})
    monkeypatch.setattr("core.llm_provider.generate", lambda prompt: "Sure, looks aligned to me.")
    ctx = SimpleNamespace(call_title="Call", deliverables="Deliverables")
    passed, info = _proposal_gate(_passing_novelty_record(ready_for_proposal=True), ctx)
    assert not passed
