"""Project scope: RIF only takes blockchain / DLT funding calls (decision 2026-11-22)."""
from __future__ import annotations

import pytest

from core.blockchain_scope import blockchain_terms_in, call_source_text


@pytest.mark.parametrize("text,expected", [
    ("Better understanding of oceanic carbon dioxide sources and sinks under climate scenarios.", False),
    ("Living labs co-creating solutions for the restoration of ecosystems.", False),
    ("Grants for developers accelerating the adoption of public blockchains in India.", True),
    ("Research on MEV and transaction ordering in Ethereum rollups.", True),
    ("Tokenized carbon credits on a distributed ledger for MRV.", True),
    # "decentralised" alone (e.g. decentralised energy) is not blockchain.
    ("Decentralised energy communities and smart grids.", False),
])
def test_blockchain_terms(text, expected):
    assert bool(blockchain_terms_in(text)) is expected


def test_scope_reads_raw_content_not_rif_metadata(tmp_path):
    artifact = tmp_path / "call.md"
    artifact.write_text(
        "# Grant: Carbon sinks\n## Domain Relevance\n- DePIN: 0.00\n- MEV: 0.00\n- Stablecoins: 0.00\n"
        "## Raw Content\nTitle: Carbon sinks\nDescription: Better understanding of land carbon sinks.\n"
        "## Tags\n#Funding #Blockchain #esg\n",
        encoding="utf-8",
    )
    assert blockchain_terms_in(call_source_text({"markdown_path": str(artifact)})) == []


@pytest.mark.parametrize("title,in_scope", [
    ("Wireless sensor network reliability research", False),
    ("DePIN: blockchain incentives for wireless sensor network reliability research", True),
])
def test_selection_applies_blockchain_scope(monkeypatch, title, in_scope):
    from datetime import UTC, datetime, timedelta
    import run_pipeline

    monkeypatch.setenv("RIF_PROJECT_SCOPE", "blockchain")
    record = {
        "title": title, "program_name": title, "status": "OPEN_CALL",
        "domain_relevance": [{"domain": "DePIN", "score": 0.75, "raw_score": 3.0, "matched_terms": ["depin"]}],
        "source_research_domains": ["DePIN"],
        "deadline": (datetime.now(UTC) + timedelta(days=14)).date().isoformat(),
        "eligibility": "Eligible applicants must be registered organizations.",
        "application_url": "https://a.org", "call_id": "CALL-A",
    }
    selected, rejected = run_pipeline.get_all_open_funding_calls({"outputs": [record]})
    assert len(selected) == (1 if in_scope else 0)
    scope_rejected = any("out of project scope" in reason for item in rejected for reason in item["reasons"])
    assert scope_rejected is (not in_scope)


def test_dataset_template_not_triggered_by_bare_emissions():
    from agents.idea_agent import evidence_gated_dataset_need

    aerosol = "Large uncertainties remain about how aerosol emissions and deposition affect carbon cycling."
    assert "MRV datasets" not in evidence_gated_dataset_need("ESG", aerosol)
    assert "MRV datasets" in evidence_gated_dataset_need("ESG", "Carbon credit registries lack interoperable MRV records.")
