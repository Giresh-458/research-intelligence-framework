"""Regression tests for the evening deep check of 2026-11-22."""
from __future__ import annotations

from types import SimpleNamespace

import pytest


def test_practitioner_github_issues_accepts_a_json_list(monkeypatch):
    """GitHub's issues API returns a list; fetch_json (objects only) failed every run."""
    import agents.practitioner_agent as pa

    class FakeResponse:
        def json(self):
            return [{"title": "Node crashes on reorg", "html_url": "https://github.com/o/r/issues/1",
                     "updated_at": "2026-11-22T00:00:00Z", "user": {"login": "dev"}, "labels": [], "body": "Steps"}]

    monkeypatch.setattr("core.http_client.get_response", lambda *a, **k: FakeResponse())
    source = SimpleNamespace(name="Repo Issues", type="github_issues", url="https://github.com/o/r", focus="bugs")
    _, content = pa.fetch_native_practitioner_source(source)
    assert "Node crashes on reorg" in content


def test_no_github_discussions_source_is_configured():
    import yaml

    text = open("sources/practitioner_sources.yaml", encoding="utf-8").read()
    assert "type: github_discussions" not in text
    yaml.safe_load(text)


def test_synthesis_title_detects_joined_placeholders():
    import inspect
    import agents.synthesis_agent as sa

    source = inspect.getsource(sa)
    assert 'representative_problem.split("|")' in source


def _topic_ctx():
    rc = SimpleNamespace(
        inference_provenance=("funder_listed_research_topics",),
        inferred_challenges=("Funder-listed research topics: Research related to the Federated Byzantine "
                             "Agreement model; Privacy-preserving technology, including private payments",),
        evidence_refs=("https://research.stellar.org/research-grants",), confidence="Low",
    )
    return SimpleNamespace(call_title="Academic Research Grants", program_name="Academic Research Grants",
                           research_context=rc)


def test_topic_programme_similarity_is_best_single_topic(monkeypatch):
    import core.semantic_retrieval as sr
    from core.mission_gate import _call_semantic_similarity

    def fake(query, docs):
        return [0.7 if "Federated Byzantine" in query else 0.2]

    monkeypatch.setattr(sr, "transformer_similarities", fake)
    record = {"title": "Reputation model for FBA validators", "evidence_snippets": ["Federated Byzantine Agreement"]}
    assert _call_semantic_similarity(record, _topic_ctx()) == 0.7


def test_topic_programme_evidence_must_be_about_blockchain(monkeypatch):
    import core.semantic_retrieval as sr
    from core.mission_gate import relevance

    monkeypatch.setenv("RIF_PROJECT_SCOPE", "blockchain")
    monkeypatch.setenv("RIF_SEMANTIC_GATE", "true")
    monkeypatch.setattr(sr, "transformer_similarities", lambda q, d: [0.8])
    off_scope = {"title": "Privacy-preserving neonate identity verification in hospitals",
                 "problem_statement": "Identity mix-ups remain a risk.", "evidence_snippets": ["Hospital wards"]}
    on_scope = {"title": "A Federated Byzantine Agreement model for offline charging stations",
                "problem_statement": "Remote sites lack connectivity.", "evidence_snippets": ["FBA consensus"]}
    from dataclasses import replace
    from tests.test_mission_gate_tiers import _ctx

    base = _ctx()
    rc = replace(base.research_context,
                 inference_provenance=("funder_listed_research_topics",),
                 inferred_challenges=_topic_ctx().research_context.inferred_challenges)
    ctx = replace(base, call_title="Academic Research Grants", program_name="Academic Research Grants",
                  research_context=rc)
    assert relevance(off_scope, ctx)["passed"] is False
    assert relevance(on_scope, ctx)["passed"] is True


def test_fba_counts_as_blockchain_technology():
    from core.blockchain_scope import blockchain_terms_in

    assert blockchain_terms_in("A Federated Byzantine Agreement model to operate offline EV supply equipment")


def test_recurring_deadline_counts_as_currentness_evidence():
    import inspect
    import agents.funding_agent as fa

    assert 'evidence.get("recurring_deadline")' in inspect.getsource(fa)


def test_pipeline_summary_keeps_selection_rejections():
    import inspect
    import run_pipeline

    source = inspect.getsource(run_pipeline)
    assert '"rejected_at_selection": rejected' in source


@pytest.mark.parametrize("url,anchor,expected_sign", [
    ("https://ethglobal.com/events/cannes2027", "ETHGlobal Cannes 2027 Hackathon", 1),
    ("https://ethglobal.com/events/scaling2023", "Scaling Ethereum 2023 Hackathon", -1),
])
def test_link_ranking_prefers_current_or_future_years(url, anchor, expected_sign):
    from core.recursive_collection import _score_link

    base = _score_link(url.replace("2027", "").replace("2023", ""), anchor.replace(" 2027", "").replace(" 2023", ""), ("ethglobal",))
    scored = _score_link(url, anchor, ("ethglobal",))
    assert (scored - base) * expected_sign > 0


def test_lab_focus_pages_avoid_known_dead_paths():
    text = open("sources/labs_sources.yaml", encoding="utf-8").read()
    for dead in ("- /ecosystem-support-program/", "- /research\n  - /ecosystem\n  - /resources", "- /en/projects/"):
        assert dead not in text


def test_arxiv_is_read_through_openalex_not_the_robots_closed_api(monkeypatch):
    import agents.literature_agent as la

    seen = {}

    def fake_fetch_json(url, params=None, **kwargs):
        seen["url"], seen["params"] = url, params
        return {"results": [{"id": "https://openalex.org/W1", "display_name": "DePIN incentives",
                             "publication_date": "2026-08-12", "abstract_inverted_index": {"Incentives": [0]},
                             "authorships": [], "doi": None,
                             "primary_location": {"landing_page_url": "https://arxiv.org/abs/2608.12576",
                                                  "source": {"display_name": "arXiv (Cornell University)"}}}]}, url

    monkeypatch.setattr("core.http_client.fetch_json", fake_fetch_json)
    monkeypatch.setattr(la, "enforce_api_spacing", lambda: None)
    papers = la.fetch_arxiv_entries("DePIN")
    assert seen["url"] == "https://api.openalex.org/works"
    assert seen["params"]["filter"] == "primary_location.source.id:S4306400194"
    assert papers and papers[0].source == "arXiv" and papers[0].url == "https://arxiv.org/abs/2608.12576"


def test_blocked_sources_replaced_with_allowed_official_ones():
    hackathons = open("sources/hackathon_sources.yaml", encoding="utf-8").read()
    regulation = open("sources/regulation_sources.yaml", encoding="utf-8").read()
    assert "url: https://www.sih.gov.in/" not in hackathons and "url: https://fil.org/events" not in hackathons
    assert "https://negd.gov.in/archive-press-release/" in hackathons
    assert "url: https://www.meity.gov.in/" not in regulation
    assert "https://www.digitalindia.gov.in/press-release/" in regulation


def test_line_structured_text_yields_separate_snippets():
    """GitHub snapshots are one item per line with no full stops; they were merged into one snippet."""
    from core.evidence import _paragraphs

    snapshot = ("GitHub repository: stellar/stellar-core\n"
                "Open issues: 332\n"
                "performance_limitation:\n"
                "- An XDR bool word other than 0 or 1 is accepted as true | https://github.com/x/1\n"
                "- Leader selects its next tx set before it closes | https://github.com/x/2\n")
    parts = _paragraphs(snapshot)
    assert len(parts) == 5
    assert any(p.startswith("- An XDR bool word") for p in parts)
    # Prose without line structure still splits into sentences.
    assert len(_paragraphs("One sentence here. Another sentence there.")) == 2


def test_readme_lead_keeps_link_text_and_drops_badges():
    import base64
    from agents.opensource_agent import _readme_lead

    md = ("# Stellar Core\n[![Build](https://ci/badge.svg)](https://ci)\n"
          "Stellar-core maintains a local copy of a cryptographic ledger. "
          "It implements the [Stellar Consensus Protocol](https://stellar.org/scp), a federated consensus protocol.\n")
    lead = _readme_lead({"content": base64.b64encode(md.encode()).decode()})
    assert "Stellar Consensus Protocol" in lead and "badge" not in lead and "\x01" not in lead


def test_off_chain_and_cryptographic_ledger_are_blockchain_terms():
    from core.blockchain_scope import blockchain_terms_in

    assert blockchain_terms_in("node of the decentralized oracle network, bridging on and off-chain computation")
    assert blockchain_terms_in("maintains a local copy of a cryptographic ledger")


def test_repository_self_description_leads_the_evidence_snippets():
    from core.evidence import build_evidence_bundle

    issues = [
        "GitHub repository: stellar/stellar-core",
        "performance_limitation:",
        "- Ledger close latency remains a bottleneck under high transaction load | https://github.com/x/1",
        "- Apply phase fails to scale with parallel transactions | https://github.com/x/2",
    ]
    self_description = [
        "Description: Reference implementation for the peer-to-peer agent that manages the Stellar network.",
        "README: Stellar-core maintains a local copy of a cryptographic ledger. It implements the Stellar Consensus Protocol.",
    ]
    without = build_evidence_bundle(raw_content="\n".join(issues), title="stellar/stellar-core", research_area=None)
    with_desc = build_evidence_bundle(raw_content="\n".join(issues[:1] + self_description + issues[1:]),
                                      title="stellar/stellar-core", research_area=None)
    assert with_desc["evidence_snippets"][0].startswith("Description:")
    assert with_desc["evidence_snippets"][1].startswith("README:")
    # The snippets chosen without the self-description are kept after it.
    assert with_desc["evidence_snippets"][2:] == without["evidence_snippets"][:4]
