"""Per-call agent findings (UI cards) and source edit/delete (Sources page)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")


def _run(tmp_path: Path) -> tuple[Path, Path]:
    run = tmp_path / "run"
    call = run / "calls" / "CALL-1"
    _write(call / "normalized" / "records.json", {"records": [{
        "agent_name": "adaptive_research", "title": "FBA reputation model",
        "source_url": "https://doi.org/10.1/x", "problem_statement": "Validator reputation remains unmeasured.",
        "evidence_snippets": ["We model validator reputation in FBA."],
        "mission_relevance": {"passed": True, "relevance_tier": "semantic_call_match", "semantic_similarity": 0.49,
                              "matched_phrases": [], "call_specific_phrases": [], "reason": "semantic match"},
    }, {
        "agent_name": "lab", "title": "Lab page", "source_url": "https://lab.example",
        "problem_statement": "No explicit problem statement found.", "evidence_snippets": [],
        "mission_relevance": {"passed": True, "matched_phrases": ["federated byzantine agreement"]},
    }]})
    _write(call / "workflow" / "mission_relevance_gate.json", {"details": [
        {"agent_name": "company", "title": "Company home", "source_url": "https://co.example",
         "passed": False, "reason": "collector quality gate failed; artifact retained for review only"},
        # Older runs: no agent_name; attributed from the agent's artifact folder.
        {"title": "Old regulation page", "source_url": "https://reg.example", "passed": False,
         "reason": "insufficient substantive mission overlap"},
    ]})
    _write(run / "intermediate" / "regulation" / "x" / "old.md",
           "# Intermediate Signal: Old regulation page\n\n## Shared Metadata\n- source: https://reg.example\n")
    return run, call


def test_findings_group_saved_decisions_by_agent(tmp_path):
    from core.call_findings import collect_call_findings

    run, call = _run(tmp_path)
    findings = collect_call_findings(run, call)
    agents = findings["agents"]
    assert findings["relevant_total"] == 2 and findings["rejected_total"] == 2
    paper = agents["adaptive_research"]["relevant"][0]
    assert paper["problem"] == "Validator reputation remains unmeasured."
    assert paper["similarity"] == 0.49
    assert agents["lab"]["relevant"][0]["problem"] is None  # placeholder is not shown as a problem
    assert agents["company"]["rejected"][0]["reason"].startswith("did not pass the collector's quality check")
    assert agents["regulation"]["rejected"][0]["title"] == "Old regulation page"
    assert agents["expert"]["relevant"] == [] and agents["expert"]["rejected"] == []


@pytest.fixture()
def sources_copy(tmp_path):
    target = tmp_path / "sources"
    target.mkdir()
    for path in Path("sources").glob("*.yaml"):
        shutil.copy(path, target / path.name)
    return target


def test_list_sources_covers_every_agent(sources_copy):
    from core import user_sources as us

    for agent in us.AGENT_FILES:
        rows = us.list_agent_sources(agent, sources_copy)
        assert rows and all(r["name"] and r["url"] for r in rows)


def test_edit_source_changes_url_everywhere_in_its_entry_and_focus(sources_copy):
    from core import user_sources as us

    us.edit_source("funding", "Stellar Academic Research Grants", "https://research.stellar.org/research-grants/",
                   "Edited focus", sources_copy)
    row = next(r for r in us.list_agent_sources("funding", sources_copy) if r["name"] == "Stellar Academic Research Grants")
    assert row["url"] == "https://research.stellar.org/research-grants/" and row["focus"] == "Edited focus"
    text = (sources_copy / "funding_sources.yaml").read_text(encoding="utf-8")
    assert "- https://research.stellar.org/research-grants/\n" in text  # discovery start URL followed the edit


def test_edit_rejects_a_url_already_used_by_another_source_of_the_agent(sources_copy):
    from core import user_sources as us

    rows = us.list_agent_sources("lab", sources_copy)
    with pytest.raises(us.UserSourceError):
        us.edit_source("lab", rows[0]["name"], rows[1]["url"], None, sources_copy)
    assert us.list_agent_sources("lab", sources_copy) == rows  # unchanged


def test_delete_curated_source(sources_copy):
    from core import user_sources as us

    before = us.list_agent_sources("lab", sources_copy)
    url = us.delete_source("lab", before[-1]["name"], sources_copy)
    after = us.list_agent_sources("lab", sources_copy)
    assert len(after) == len(before) - 1 and url == before[-1]["url"]
    assert all(r["name"] != before[-1]["name"] for r in after)


def test_deleting_the_last_source_of_a_section_removes_the_empty_section(sources_copy):
    import yaml
    from core import user_sources as us

    path = sources_copy / "regulation_sources.yaml"
    before = yaml.safe_load(path.read_text(encoding="utf-8"))["regulation_sources"]
    assert [e["name"] for e in before["vehicle_standards"]] == ["ISO/SAE 21434"]
    us.delete_source("regulation", "ISO/SAE 21434", sources_copy)
    after = yaml.safe_load(path.read_text(encoding="utf-8"))["regulation_sources"]
    assert "vehicle_standards" not in after
    assert all(isinstance(v, list) and v for v in after.values())


@pytest.mark.parametrize("url,site", [
    ("https://stackoverflow.com/questions/tagged/blockchain", "stackoverflow"),
    ("https://ethereum.stackexchange.com/", "ethereum"),
])
def test_stack_exchange_site_comes_from_the_source_url(monkeypatch, url, site):
    from types import SimpleNamespace
    import agents.practitioner_agent as pa

    seen = {}

    def fake_fetch_json(api, params=None, **kwargs):
        seen.update(params or {})
        return {"items": []}, api

    monkeypatch.setattr("core.http_client.fetch_json", fake_fetch_json)
    pa.fetch_native_practitioner_source(SimpleNamespace(name="SE", type="stack_overflow", url=url, focus="smart contract security"))
    assert seen["site"] == site
