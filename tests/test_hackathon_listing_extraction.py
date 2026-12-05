"""The hackathon agent must find events on real (plain-text) listing pages.

Regression: the splitter only understood markdown headings, but the crawler stores
trafilatura's plain text. A real listing with two dated hackathons extracted zero
sections, so the agent reported "66 pages read, no specific event" and produced no
documents for the whole source.
"""
from __future__ import annotations

from agents import hackathon_agent as h

PLAIN_LISTING = """ETHGlobal Cannes 2027
July 10 - 12, 2027
Join builders in Cannes for a 36-hour hackathon. Prize pool $500,000 across 8 tracks. Register now.

ETHGlobal New York 2027
September 26-28, 2027
A weekend hackathon of building in NYC. Register now. Prizes for top projects.
"""

MD_LISTING = """## ETHGlobal Cannes 2027
July 10 - 12, 2027
Join builders in Cannes for a 36-hour hackathon. Prize pool $500,000 across 8 tracks. Register now.

## ETHGlobal Lisbon 2027
October 5, 2027
Hackathon in Lisbon. Register now. Prizes for the best projects.
"""


def test_plain_text_listing_yields_every_event():
    sections = h.extract_hackathon_event_sections(PLAIN_LISTING)
    titles = [title for title, _ in sections]
    assert titles == ["ETHGlobal Cannes 2027", "ETHGlobal New York 2027"]


def test_markdown_listing_still_works():
    titles = [title for title, _ in h.extract_hackathon_event_sections(MD_LISTING)]
    assert titles == ["ETHGlobal Cannes 2027", "ETHGlobal Lisbon 2027"]


def test_a_date_line_is_never_treated_as_an_event_title():
    titles = [title for title, _ in h.extract_hackathon_event_sections(PLAIN_LISTING)]
    assert not any("July" in title or "September" in title for title in titles)


def test_a_page_without_event_wording_is_still_rejected():
    # No "hackathon"/"challenge"/"contest" anywhere: must stay rejected (precision).
    body = ("ETHGlobal New York 2027\nSeptember 26-28, 2027\n"
            "A weekend of building in NYC. Register now. Prizes for top projects.")
    assert not h.has_specific_hackathon_details("ETHGlobal New York 2027", body)


def test_a_dated_single_event_page_is_accepted():
    body = ("ETHGlobal Seoul 2027\nNovember 15, 2027\n"
            "Join us for a 48-hour hackathon. Prize pool $250,000. Registration is open.")
    assert h.has_specific_hackathon_details("ETHGlobal Seoul 2027", body)


def test_undated_listings_are_rejected():
    # A list of names with no dates cannot be attributed to a specific event.
    assert h.extract_hackathon_event_sections("ETHGlobal\nDevfolio\nGitcoin") == []
