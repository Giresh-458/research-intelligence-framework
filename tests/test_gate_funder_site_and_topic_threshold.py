"""Gate regressions from the live 2026-11-22 Stellar run (CALL-61221696587E).

Observed false negative: SDF's own publications page (Federated Byzantine
Agreement / formal verification work) was rejected at cosine 0.415.
Observed false positive: a biometric identity-verification paper was kept on
cosine 0.516 alone, with no listed topic matched.
"""
from types import SimpleNamespace

import pytest

from core.mission_gate import relevance

STELLAR_TOPICS = (
    "Funder-listed research topics: Privacy-preserving technology, including improvements to both "
    "efficiency and regulatory compliance of private payments; Formal verification, including "
    "verification of smart contracts and distributed systems; Byzantine fault tolerant, Sybil-resistant, "
    "open peer-to-peer networks; Research related to the Federated Byzantine Agreement model; "
    "Empirical studies of the Stellar network",
)


def _stellar_ctx():
    rc = SimpleNamespace(
        inference_provenance=("funder_listed_research_topics",),
        inferred_challenges=STELLAR_TOPICS,
        evidence_refs=("https://research.stellar.org/research-grants",),
        technology_themes=("distributed systems", "networks", "distributed ledgers decentralized exchanges"),
        funding_priorities=(),
        target_outcomes=(),
        selected_domains=(),
        domain="General",
        domain_relevance=(),
    )
    return SimpleNamespace(
        call_title="Academic Research Grants",
        program_name="Academic Research Grants",
        source_url="https://research.stellar.org/research-grants",
        research_area="General",
        research_priorities=[],
        research_context=rc,
    )


SDF_PUBLICATIONS = {
    "agent_name": "lab",
    "title": "Stellar Development Foundation Research",
    "source_url": "https://research.stellar.org/publications",
    "problem_statement": "No explicit problem statement found.",
    "context_summary": "Publications co-authored by SDF researchers.",
    "evidence_snippets": [
        "Constellation: Peer-to-Peer Overlays for Federated Byzantine Agreement Systems",
        "Simple-IT: Practical Low-Latency Signature-Free BFT Consensus",
        "Formal Modeling and Verification of a Federated Byzantine Agreement Algorithm",
        "Research on distributed systems, consensus and formal verification.",
    ],
}


def _enable_gate(monkeypatch, similarity):
    import core.semantic_retrieval as sr

    monkeypatch.setenv("RIF_SEMANTIC_GATE", "true")
    monkeypatch.setenv("RIF_PROJECT_SCOPE", "blockchain")
    monkeypatch.setattr(sr, "transformer_similarities", lambda q, docs: [similarity])


def test_funders_own_page_with_call_phrase_passes_despite_low_cosine(monkeypatch):
    _enable_gate(monkeypatch, 0.415)

    result = relevance(SDF_PUBLICATIONS, _stellar_ctx())

    assert result["passed"] is True
    assert result["relevance_tier"] == "call_specific"
    assert "semantic floor waived" in result["reason"]
    assert "research.stellar.org" in result["reason"]


def test_funders_host_without_call_phrase_is_still_rejected(monkeypatch):
    _enable_gate(monkeypatch, 0.415)
    record = {
        "agent_name": "lab",
        "title": "Stellar Development Foundation Careers",
        "source_url": "https://research.stellar.org/careers",
        "problem_statement": "No explicit problem statement found.",
        "evidence_snippets": ["We are hiring a Director of Research for the foundation."],
    }

    result = relevance(record, _stellar_ctx())

    assert result["passed"] is False


def test_topic_listing_programme_rejects_generic_semantic_only_match(monkeypatch):
    _enable_gate(monkeypatch, 0.516)
    record = {
        "agent_name": "literature",
        "title": "Privacy-Preserving Session-Bound Mother-Neonate Identity Verification with Permissioned Blockchain Audit Anchoring",
        "source_url": "https://doi.org/10.47191/etj/v11i07.29",
        "problem_statement": "No explicit problem statement found.",
        "context_summary": "A privacy-preserving audit protocol for biometric enrollment and verification on a permissioned ledger.",
        "evidence_snippets": [
            "This work describes an implementation of this protocol in Solidity 0.8.30 and provides metrics for gas use.",
        ],
    }

    result = relevance(record, _stellar_ctx())

    assert result["passed"] is False
    assert "below the 0.6 bar" in result["reason"]


@pytest.mark.parametrize("similarity,expected", [(0.599, False), (0.60, True)])
def test_topic_listing_threshold_boundary(monkeypatch, similarity, expected):
    """Semantic-only evidence (no call wording) needs the higher topic bar."""
    _enable_gate(monkeypatch, similarity)
    record = {
        "agent_name": "literature",
        "title": "Verifiable delay functions for distributed consensus",
        "problem_statement": "No explicit problem statement found.",
        "evidence_snippets": [
            "Verifiable delay functions slow down adversarial consensus participants on a blockchain.",
            "Our blockchain deployment measures validator latency under adversarial scheduling.",
        ],
    }

    result = relevance(record, _stellar_ctx())

    assert result["call_specific_phrases"] == []
    assert result["passed"] is expected


def test_exact_funder_topic_phrase_keeps_the_normal_floor(monkeypatch):
    """An exact listed-topic phrase is explicit evidence, so the higher topic bar must not apply.

    Live 2026-11-23 regression: stellar/stellar-core (phrase 'stellar network', cosine
    0.509) and a paper on the listed topic 'privacy preserving technology' (0.520) were
    both dropped once the topic-listing bar rose to 0.60.
    """
    _enable_gate(monkeypatch, 0.509)
    for title, url, snippets, phrase in (
        ("stellar/stellar-core", "https://github.com/stellar/stellar-core",
         ["Stellar network core implementation, a blockchain ledger with federated Byzantine agreement consensus.",
          "Validators run federated Byzantine agreement consensus on the Stellar network."],
         "stellar network"),
        ("Privacy Preserving Technologies", "https://doi.org/10.36948/ijfmr.2024.v06i06.30106",
         ["Privacy preserving technology for blockchain-based identity and payments.",
          "The blockchain ledger stores only pseudonymous commitments."],
         "privacy preserving technology"),
    ):
        record = {
            "agent_name": "opensource",
            "title": title,
            "source_url": url,
            "problem_statement": "No explicit problem statement found.",
            "evidence_snippets": snippets,
        }
        result = relevance(record, _stellar_ctx())
        assert phrase in result["call_specific_phrases"], (title, result["call_specific_phrases"])
        assert result["passed"] is True, (title, result["reason"])
        assert result["reason"].startswith("substantive mission overlap") or result["relevance_tier"]


def test_semantic_only_match_still_needs_the_higher_topic_bar(monkeypatch):
    """Without any call wording, a topic-listing programme keeps the 0.60 requirement."""
    _enable_gate(monkeypatch, 0.516)
    monkeypatch.setenv("RIF_PROJECT_SCOPE", "all")
    record = {
        "agent_name": "literature",
        "title": "Privacy-Preserving Session-Bound Mother-Neonate Identity Verification",
        "problem_statement": "No explicit problem statement found.",
        "evidence_snippets": ["A biometric audit protocol implemented in Solidity for a permissioned ledger."],
    }

    result = relevance(record, _stellar_ctx())

    assert result["passed"] is False
    assert result["call_specific_phrases"] == []
    assert "below the 0.6 bar" in result["reason"]


def test_call_phrase_naming_the_funders_system_passes_despite_low_cosine(monkeypatch):
    """Live 2026-11-23: stellar/stellar-protocol matched 'stellar network' but scored 0.409."""
    _enable_gate(monkeypatch, 0.409)
    record = {
        "agent_name": "opensource",
        "title": "stellar/stellar-protocol",
        "source_url": "https://github.com/stellar/stellar-protocol",
        "problem_statement": "No explicit problem statement found.",
        "evidence_snippets": [
            "Developer discussion about possible changes to the Stellar network protocol.",
            "Proposals for consensus changes on the Stellar network.",
        ],
    }

    result = relevance(record, _stellar_ctx())

    assert "stellar network" in result["call_specific_phrases"]
    assert result["passed"] is True
    assert "names the funder's own system" in result["reason"]


def test_generic_call_phrase_does_not_get_the_funder_system_exemption(monkeypatch):
    """A phrase with no token from the funder's own host still needs the semantic floor."""
    _enable_gate(monkeypatch, 0.409)
    record = {
        "agent_name": "opensource",
        "title": "Distributed systems observability toolkit",
        "source_url": "https://github.com/example/observability",
        "problem_statement": "No explicit problem statement found.",
        "evidence_snippets": [
            "A toolkit for distributed systems tracing on a blockchain.",
            "Metrics collection for distributed systems operators on a blockchain.",
        ],
    }

    result = relevance(record, _stellar_ctx())

    assert "distributed systems" in result["call_specific_phrases"]
    assert result["passed"] is False
    assert "semantically unrelated" in result["reason"]


def test_repository_owned_by_the_funder_passes_without_call_phrasing(monkeypatch):
    """Live 2026-11-23: stellar core issues (throughput, commit/apply) scored 0.381."""
    _enable_gate(monkeypatch, 0.381)
    record = {
        "agent_name": "practitioner",
        "title": "stellar/stellar-core",
        "source_url": "https://github.com/stellar/stellar-core",
        "problem_statement": "No explicit problem statement found.",
        "evidence_snippets": [
            "The next tx set completed during the commit, and a cheaper apply path holds 10,000 TPS.",
            "Engineering discussion of ledger close timing and transaction set application.",
        ],
    }

    result = relevance(record, _stellar_ctx())

    assert result["passed"] is True
    assert "funding organisation" in result["reason"]


def test_repository_not_owned_by_the_funder_gets_no_exemption(monkeypatch):
    _enable_gate(monkeypatch, 0.381)
    record = {
        "agent_name": "practitioner",
        "title": "example/stellar-tools",
        "source_url": "https://github.com/example/stellar-tools",
        "problem_statement": "No explicit problem statement found.",
        "evidence_snippets": [
            "Throughput notes for a ledger database.",
            "Commit and apply benchmarking notes.",
        ],
    }

    result = relevance(record, _stellar_ctx())

    assert result["passed"] is False
