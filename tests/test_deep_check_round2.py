"""Regression tests for the 2026-11-22 deep-check fixes (second batch)."""
from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest


ARTIFACT = """# Intermediate Signal: Example paper

## Shared Metadata
- agent_name: literature
- funding_call_id: CALL-1
- funding_call_ids: CALL-1
- layer: Literature
- research_area: ESG
- run_id: run-1
- source: https://doi.org/10.1/example
- title: Example paper

## Evidence Bundle
### Page Title
Example paper
### Key Paragraphs
- Restoration efforts often face significant challenges, including limited scalability and uncertain outcomes.
### Evidence Snippets
- Restoration efforts often face significant challenges, including limited scalability and uncertain outcomes.
"""


def test_record_id_does_not_depend_on_where_the_run_folder_is(tmp_path):
    from core.normalization import normalize_intermediate_artifact

    first = tmp_path / "a" / "run" / "intermediate" / "literature" / "esg" / "paper.md"
    second = tmp_path / "moved" / "elsewhere" / "run" / "intermediate" / "literature" / "esg" / "paper.md"
    for path in (first, second):
        path.parent.mkdir(parents=True)
        path.write_text(ARTIFACT, encoding="utf-8")
    assert normalize_intermediate_artifact(first)["record_id"] == normalize_intermediate_artifact(second)["record_id"]


def test_record_id_still_differs_between_artifacts(tmp_path):
    from core.normalization import normalize_intermediate_artifact

    base = tmp_path / "run" / "intermediate" / "literature" / "esg"
    base.mkdir(parents=True)
    (base / "one.md").write_text(ARTIFACT, encoding="utf-8")
    (base / "two.md").write_text(ARTIFACT, encoding="utf-8")
    assert normalize_intermediate_artifact(base / "one.md")["record_id"] != normalize_intermediate_artifact(base / "two.md")["record_id"]


def test_registry_sync_does_not_rewrite_an_unchanged_registry(tmp_path):
    from core.source_registry import SOURCE_REGISTRY_PATH, sync_source_registry

    registry = tmp_path / "source_registry.json"
    shutil.copy(SOURCE_REGISTRY_PATH, registry)
    sync_source_registry(registry_path=registry)
    first = registry.read_bytes()
    sync_source_registry(registry_path=registry)
    assert registry.read_bytes() == first


def test_expert_recency_follows_the_calendar_year():
    from agents.expert_agent import compute_collaboration_fit_score

    this_year = str(datetime.now(UTC).year)
    with_year = compute_collaboration_fit_score("ESG", "", f"Published in {this_year}", "", "")
    without = compute_collaboration_fit_score("ESG", "", "Published long ago", "", "")
    assert with_year > without


def test_novelty_result_names_the_single_database_searched(monkeypatch):
    import core.novelty_search as ns

    monkeypatch.setattr(ns.OpenAlexSearcher, "search", lambda self, problem: {"novelty_status": "NO_RESULT", "search_coverage": 1.0})
    result = ns.perform_novelty_search("Restoration efforts face limited scalability in degraded catchments.")
    assert result["search_sources"] == ["OpenAlex"]
    assert "does not establish novelty" in result["coverage_note"]


@pytest.mark.parametrize("sentence,expected", [
    # HORIZON-NATURE-2027-01-02 (open RIA missed on 2026-11-22).
    ("However, as the IPBES Business and Biodiversity Assessment states, it is necessary to address the "
     "biodiversity impacts and dependencies of these industries and the underlying societal demand to reduce trade-offs.", True),
    ("Scope: Europe faces increasing challenges due to soil degradation, loss of biodiversity, and climate change.", True),
    # Not problems: shared-challenge phrasing and a plain objective without a contrast.
    ("The Mission encourages collaborations between regional and local authorities facing similar challenges.", False),
    ("It is necessary to address the following topics in the proposal work plan and budget.", False),
])
def test_funding_problem_patterns(sentence, expected):
    from core.problem_extraction import _is_funding_limitation

    assert _is_funding_limitation(sentence) is expected


def test_imperative_include_is_an_instruction_not_a_problem():
    from core.problem_extraction import _is_objective_or_task_statement

    assert _is_objective_or_task_statement(
        "Include measures to address the institutional barriers that hinder access to housing in the selected neighbourhoods."
    )


def test_eu_expected_outcome_is_extracted_as_deliverables():
    import re
    from agents.funding_agent import _extract_section_value

    content = (
        "Title: Better understanding of carbon sinks\n"
        "Description: Expected Outcome: Project results are expected to contribute to some of the following "
        "expected outcomes: Better understanding of oceanic carbon dioxide sources and sinks; More consistent "
        "representation of lateral transfers of carbon.\n"
    )
    value = _extract_section_value(
        re.sub(r"(?im)^(\s*)Description:\s*", r"\1", content),
        ("deliverables", "expected deliverables", "required outputs", "expected outcomes", "expected outcome"),
    )
    assert value and value.startswith("Project results are expected to contribute")


def test_alignment_prompt_uses_call_outcomes_and_not_idea_boilerplate(monkeypatch):
    from types import SimpleNamespace
    import agents.proposal_agent as pa

    seen = {}
    monkeypatch.setattr(pa, "mission_relevance", lambda *a, **k: {"passed": True, "score": 0.9})

    def fake_generate(prompt):
        seen["prompt"] = prompt
        return '{"aligned": true, "reason": "in scope"}'

    monkeypatch.setattr("core.llm_provider.generate", fake_generate)
    record = {
        "title": "Idea", "problem": "Aerosol deposition impacts on carbon cycling remain poorly quantified.",
        "gap": "Provisional research gap: the collected evidence contains 2 unresolved-limitation signal(s)",
        "idea": "rather than leaving it as a broad ecosystem recommendation",
        "validation": {"ready_for_proposal": True, "novelty_status": "external_search_completed",
                       "novelty_search": {"novelty_status": "NO_OVERLAP_IN_SEARCH"}},
    }
    ctx = SimpleNamespace(call_title="Carbon sinks", deliverables="Better understanding of oceanic CO2 sources and sinks",
                          research_context=None)
    passed, _ = pa._proposal_gate(record, ctx)
    assert passed
    assert "Better understanding of oceanic CO2 sources and sinks" in seen["prompt"]
    assert "unresolved-limitation signal" not in seen["prompt"]
    assert "broad ecosystem recommendation" not in seen["prompt"]


def test_recording_a_source_check_does_not_touch_the_tracked_registry(tmp_path):
    from core.source_registry import (
        SOURCE_REGISTRY_PATH, _load_registry, _save_registry, load_source_registry, record_source_check_result,
    )

    registry = tmp_path / "source_registry.json"
    _save_registry(_load_registry(SOURCE_REGISTRY_PATH), registry)
    before = registry.read_bytes()
    source_id = load_source_registry(registry)[0]["source_id"]

    assert record_source_check_result(source_id=source_id, checked_at="2030-01-01T00:00:00+00:00",
                                      content_hash="abc", registry_path=registry)
    assert registry.read_bytes() == before  # curated file unchanged
    merged = {e["source_id"]: e for e in load_source_registry(registry)}[source_id]
    assert merged["last_checked"] == "2030-01-01T00:00:00+00:00" and merged["content_hash"] == "abc"
    assert (tmp_path / "source_registry_state.json").exists()
