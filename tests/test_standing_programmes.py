"""Standing (rolling) research programmes such as Stellar's academic grants (2026-11-22)."""
from __future__ import annotations

from datetime import date

import pytest

STELLAR_TEXT = """# Academic Research Grants
The Stellar Development Foundation is soliciting proposals for scientific, technological, economic, and legal research advancing the foundation's goals of financial inclusion, fast and inexpensive cross-border payments, efficient decentralized markets, and other beneficial applications of blockchain technology.
Awards will be provided to academic institutions as unrestricted gifts intended to support an individual with PI status. To qualify, your institution must be a degree-granting institution whose primary mission is research or higher education.
## Topics
Topics of interest include but are not limited to:
  * Privacy-preserving technology, including improvements to both efficiency and regulatory compliance of private payments
  * Formal verification, including verification of smart contracts and distributed systems
  * Market mechanisms for decentralized finance
Proposals should propose to make novel scientific contributions.
## Applying for a grant
We review grant proposals quarterly. The submission deadlines are March 31, June 30, September 30, and December 31. There is a limit of maximum 2 submissions per calendar year.
"""


@pytest.mark.parametrize("today,expected", [
    (date(2026, 11, 22), "2026-12-31"),
    (date(2027, 1, 5), "2027-03-31"),
    (date(2026, 6, 30), "2026-06-30"),
])
def test_next_recurring_deadline(today, expected):
    from agents.funding_agent import next_recurring_deadline

    result = next_recurring_deadline(STELLAR_TEXT, today=today)
    assert result is not None
    assert result[0] == expected
    assert "March 31, June 30" in result[1]


@pytest.mark.parametrize("text", [
    "Applications deadline: March 31. Submit via the portal.",  # one-off, year omitted, no recurrence cue
    "The deadline was March 31, 2026 and the call is now closed.",  # dated
])
def test_one_off_or_dated_deadlines_are_not_recurring(text):
    from agents.funding_agent import next_recurring_deadline

    assert next_recurring_deadline(text, today=date(2026, 11, 22)) is None


def test_funder_listed_topics_are_verbatim():
    from agents.funding_agent import funder_listed_research_topics

    topics = funder_listed_research_topics(STELLAR_TEXT)
    assert topics[0].startswith("Privacy-preserving technology")
    assert "Market mechanisms for decentralized finance" in topics


def test_institution_eligibility_is_substantive():
    from core.funding_selection import has_substantive_eligibility_evidence

    assert has_substantive_eligibility_evidence(
        "To qualify, your institution must be a degree-granting institution whose primary mission is research."
    )


def test_standing_programme_is_open_with_topics_as_low_confidence_focus(monkeypatch):
    from agents.funding_agent import FundingDocument, analyze_document

    doc = FundingDocument(
        organization="Stellar Academic Research Grants",
        title="Academic Research Grants",
        source="https://research.stellar.org/research-grants",
        source_type="web",
        content=STELLAR_TEXT,
        year=2026,
    )
    analysis = analyze_document(doc)
    assert analysis.status == "OPEN_CALL"
    assert analysis.deadline and analysis.deadline >= date.today().isoformat()
    context = analysis.research_context
    assert context["inference_provenance"] == ["funder_listed_research_topics"]
    assert context["confidence"] == "Low"
    assert context["inferred_challenges"][0].startswith("Funder-listed research topics: Privacy-preserving")
    assert "March 31, June 30" in analysis.evidence["recurring_deadline"]


def test_paused_standing_programme_is_not_opened():
    from agents.funding_agent import FundingDocument, analyze_document

    doc = FundingDocument(
        organization="Example", title="Example Research Grants", source="https://example.org/grants",
        source_type="web", content=STELLAR_TEXT + "\nSubmissions are paused until further notice.\n", year=2026,
    )
    assert analyze_document(doc).status != "OPEN_CALL"


def test_empty_esp_wishlist_is_an_explicit_empty_state():
    from core.crawl4ai_web import _reports_no_active_funding

    assert _reports_no_active_funding(
        "https://esp.ethereum.foundation/applicants/wishlist", "How to Apply",
        "Wishlist Applications ... No Wishlist Available There are currently no active wishlists available for application.",
    )
    assert not _reports_no_active_funding(
        "https://esp.ethereum.foundation/applicants/wishlist", "How to Apply",
        "Wishlist Applications. Select from the available Wishlist items below: Light client research.",
    )


def test_topic_programmes_search_each_topic_with_blockchain_anchor():
    from types import SimpleNamespace
    from core.funding_context import generate_funding_queries

    rc = SimpleNamespace(
        confidence="Low", inference_provenance=("funder_listed_research_topics",),
        inferred_challenges=("Funder-listed research topics: Formal verification, including verification of smart "
                             "contracts; Research related to the Federated Byzantine Agreement model; "
                             "Market mechanisms for decentralized finance",),
        technology_themes=("research higher education",), funding_priorities=(), target_outcomes=(),
        investigation_questions=(), evidence_refs=("https://research.stellar.org/research-grants",),
    )
    ctx = SimpleNamespace(call_title="Academic Research Grants", program_name="Academic Research Grants",
                          research_context=rc, research_priorities=[])
    queries = generate_funding_queries(ctx, max_queries=6)
    assert queries == [
        "Formal verification blockchain",
        "Federated Byzantine Agreement model",  # FBA is itself a blockchain term
        "Market mechanisms for decentralized finance",
    ]


def test_contextual_this_link_submission_route_is_the_application_url():
    from agents.funding_agent import _extract_application_url

    text = ("Your proposal should be in PDF format.\nTo submit, please follow "
            "[this link](https://airtable.com/appX/pagY/form). If you have any questions, please e-mail us.")
    assert _extract_application_url(text) == "https://airtable.com/appX/pagY/form"
    # An unrelated "this link" with no submission context is not an application route.
    assert _extract_application_url("Read more about our history at [this link](https://example.org/history).") is None


def test_to_qualify_sentence_is_eligibility_evidence():
    from agents.funding_agent import FundingDocument, analyze_document
    from core.funding_selection import has_substantive_eligibility_evidence

    doc = FundingDocument(organization="Stellar Academic Research Grants", title="Academic Research Grants",
                          source="https://research.stellar.org/research-grants", source_type="web",
                          content=STELLAR_TEXT, year=2026)
    assert has_substantive_eligibility_evidence(analyze_document(doc).evidence.get("eligibility"))
