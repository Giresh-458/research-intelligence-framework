"""Domain-only (non-blockchain) calls must be classified separately from blockchain calls."""
import json
from pathlib import Path

from core.domain_calls import collect_domain_calls, collect_other_blockchain


def _artifact(*, title: str, status: str, raw: str, domain: str, score: float,
              url: str, deadline: str = "2027-01-15") -> str:
    return f"""# Grant: {title}

        ## Status
        {status}

        ## Funding Body
        Example Funder

        ## Deadlines
        Opening Date: Unknown
        Deadline: {deadline}

        ## Requirements
        Eligibility: Research institutions in EU member states may apply.
        Geography: EU

        ## Focus Area
        General

        ## Domain Relevance
                - 1. {domain}: {score:.2f} (market evidence)
        - 2. DID: 0.00 (no direct evidence)

        ## Source Details
        Source: {url}

        ## Raw Content
        {raw}
"""


def _run(tmp_path: Path, artifacts: list[str]) -> Path:
    run = tmp_path / "run"
    folder = run / "intermediate" / "funding" / "funder"
    folder.mkdir(parents=True)
    for index, text in enumerate(artifacts):
        (folder / f"grant-{index}.md").write_text(text, encoding="utf-8")
    return run


def test_domain_only_calls_exclude_blockchain_and_closed(tmp_path: Path):
    run = _run(tmp_path, [
        # Open, ESG, no blockchain -> included
        _artifact(title="Climate adaptation call", status="OPEN_CALL",
                  raw="Climate change mitigation research for cities.",
                  domain="ESG", score=1.0, url="https://example.org/eu-climate"),
        # Open, ESG, but blockchain content -> must stay in the blockchain tab
        _artifact(title="Blockchain carbon markets call", status="OPEN_CALL",
                  raw="Blockchain-based carbon credits and smart contracts for EU climate policy.",
                  domain="ESG", score=1.0, url="https://example.org/blockchain-carbon"),
        # Closed -> excluded
        _artifact(title="Closed climate call", status="CLOSED_CALL",
                  raw="Climate change mitigation research for cities.",
                  domain="ESG", score=1.0, url="https://example.org/closed"),
        # Open, domain score below the 0.30 floor -> excluded
        _artifact(title="Weak domain match", status="OPEN_CALL",
                  raw="Generic research programme with no domain evidence.",
                  domain="ESG", score=0.10, url="https://example.org/weak"),
    ])

    result = collect_domain_calls(run)

    assert result["total"] == 1
    call = result["calls"][0]
    assert call["title"] == "Climate adaptation call"
    assert call["domain"] == "ESG"
    assert call["url"] == "https://example.org/eu-climate"
    assert call["deadline"] == "2027-01-15"
    assert "Research institutions" in call["eligibility"]
    assert call["domain_evidence"] == "market evidence"
    assert set(result["by_domain"]) == {"ESG"}


def test_no_run_folder_returns_empty(tmp_path: Path):
    result = collect_domain_calls(tmp_path / "missing")
    assert result == {"calls": [], "by_domain": {}, "counts": {}, "total": 0}


def test_other_blockchain_lists_unqualified_calls_with_their_reason(tmp_path: Path):
    run = _run(tmp_path, [
        _artifact(title="Qualified blockchain call", status="OPEN_CALL",
                  raw="Blockchain consensus for carbon markets. Smart contracts settle allowances.",
                  domain="ESG", score=1.0, url="https://example.org/qualified"),
        _artifact(title="Accelerator grant", status="OPEN_CALL",
                  raw="Blockchain accelerator for founders. Smart contract funding available.",
                  domain="Stablecoins", score=0.9, url="https://example.org/accel"),
        _artifact(title="Closed blockchain call", status="CLOSED_CALL",
                  raw="Blockchain accelerator for founders. Smart contract funding available.",
                  domain="Stablecoins", score=0.9, url="https://example.org/closed"),
    ])
    workflow = run / "workflow"
    workflow.mkdir()
    (workflow / "pipeline_summary.json").write_text(json.dumps({
        "rejected_at_selection": [{
            "title": "Accelerator grant",
            "source_url": "https://example.org/accel",
            "reasons": ["insufficient evidence for a verified individual call"],
        }],
    }), encoding="utf-8")

    other = collect_other_blockchain(
        run, qualified_urls={"https://example.org/qualified"}
    )

    assert [call["title"] for call in other] == ["Accelerator grant"]
    assert other[0]["reason"] == "insufficient evidence for a verified individual call"
    assert other[0]["blockchain"] is True
