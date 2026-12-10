"""The funding call's full queries must reach the literature providers."""
import urllib.parse
from datetime import UTC, datetime

import pytest

import agents.literature_agent as lit
import core.http_client as http_client
from core.funding_context import current_funding_queries

QUERIES = [
    "Privacy-preserving technology blockchain",
    "Formal verification blockchain",
    "Byzantine fault tolerant peer-to-peer networks blockchain",
    "Federated Byzantine Agreement model",
    "Market mechanisms for decentralized finance",
    "Scalability solutions for order-books and smart-contracts",
]


@pytest.fixture
def call_queries():
    token = current_funding_queries.set(list(QUERIES))
    yield
    current_funding_queries.reset(token)


def test_search_terms_without_area_are_the_full_call_queries(call_queries):
    assert lit._search_terms(None) == QUERIES


def test_search_terms_with_area_keep_every_call_query_first(call_queries):
    assert lit._search_terms("MEV")[: len(QUERIES)] == QUERIES


def test_openalex_searches_every_call_query(call_queries, monkeypatch):
    sent = []

    def fake_fetch_json(url, params=None, **kwargs):
        sent.append(params["search"])
        return {"results": []}, None

    monkeypatch.setattr(http_client, "fetch_json", fake_fetch_json)
    monkeypatch.setattr(lit, "enforce_api_spacing", lambda: None)
    lit.fetch_openalex_entries(None)

    assert sent == QUERIES


def test_paper_without_authors_is_skipped_not_fatal(tmp_path, monkeypatch):
    now = datetime.now(UTC)

    def paper(title, authors):
        return lit.Paper(
            title=title, summary="A study.", url=f"https://doi.org/10.1/{len(title)}",
            published=now, authors=authors, source="Crossref", source_id=title,
            doi=None, venue=None, retrieval_timestamp="",
        )

    found = [paper("Has authors", ["A. Author"]), paper("No authors at all", []), paper("Blank author", [" "])]
    monkeypatch.setattr(lit, "fetch_arxiv_entries", lambda _area: found)
    for name in ("fetch_openalex_entries", "fetch_semanticscholar_entries", "fetch_crossref_entries"):
        monkeypatch.setattr(lit, name, lambda _area: [])
    monkeypatch.setattr(lit, "score_paper", lambda candidate, _area, _now: candidate)
    monkeypatch.setattr(lit, "semantic_rerank", lambda candidates, _query: candidates)
    connection = lit.db_connect(tmp_path / "papers.db")
    lit.init_papers_db(connection)
    try:
        kept = lit.process_area(connection, None, tmp_path / "out", now, return_papers=True)
    finally:
        connection.close()

    assert [p.title for p in kept] == ["Has authors"]


def test_crossref_sends_one_request_per_call_query_and_dedupes(call_queries, monkeypatch):
    sent = []

    def fake_provider_json(url, source_name, extra_headers=None):
        sent.append(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["query"][0])
        return {"message": {"items": [{"title": ["Same paper"], "DOI": "10.1/same"}]}}

    monkeypatch.setattr(lit, "_fetch_provider_json", fake_provider_json)
    monkeypatch.setattr(lit, "enforce_api_spacing", lambda: None)
    papers = lit.fetch_crossref_entries(None)

    assert sent == QUERIES
    assert len(papers) == 1
