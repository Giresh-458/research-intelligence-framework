"""End-to-end: the hackathon agent keeps documents from a plain listing page.

Uses the real build_auto_documents loop with a stubbed crawler, so the extraction,
filter and document creation are all exercised.
"""
from __future__ import annotations

import pytest

from core.crawl_context import CrawlContext, current_crawl_context
from core.recursive_collection import RecursivePage


PLAIN_LISTING = """ETHGlobal Cannes 2027
July 10 - 12, 2027
Join builders in Cannes for a 36-hour hackathon. Prize pool $500,000 across 8 tracks. Register now.

ETHGlobal Lisbon 2027
October 5, 2027
Hackathon in Lisbon. Register now. Prizes for the best projects.
"""


def test_agent_keeps_events_from_a_plain_listing(monkeypatch, tmp_path):
    import agents.hackathon_agent as hackathon

    monkeypatch.setattr(hackathon, "load_sources", lambda path: [
        type("S", (), {"name": "ETHGlobal", "url": "https://ethglobal.com/events",
                       "type": "website", "focus": "hackathons", "auto_collect": True})(),
    ])
    monkeypatch.setattr(hackathon, "fetch_html", lambda url: "<html>listing</html>")

    pages = [
        RecursivePage(url="https://ethglobal.com/events", title="ETHGlobal", content=PLAIN_LISTING,
                      depth=0, link_score=1, parent_url=None),
    ]
    monkeypatch.setattr(hackathon, "collect_recursive_pages_with_review",
                        lambda **kwargs: (pages, {"review_id": "test", "pages": 1, "links": []}))
    monkeypatch.setattr(hackathon, "save_recursive_review", lambda review: None)
    # imported inside the function body, so patch it where it lives
    import core.agent_interface as agent_interface
    monkeypatch.setattr(agent_interface, "recursive_collection_failure_warnings",
                        lambda *a, **k: [], raising=False)
    monkeypatch.setattr(hackathon, "update_recursive_review", lambda *a, **k: None)
    monkeypatch.setattr(hackathon, "is_relevant", lambda text, area: True)
    monkeypatch.setattr(hackathon, "current_run_id", lambda: None)

    token = current_crawl_context.set(CrawlContext())
    try:
        documents = hackathon.build_auto_documents(tmp_path / "hackathon_sources.yaml")
    finally:
        current_crawl_context.reset(token)

    names = [document.challenge_name for document in documents]
    assert "ETHGlobal Cannes 2027" in names, names
    assert "ETHGlobal Lisbon 2027" in names, names
