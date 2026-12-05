"""Real integration check: an agent resumes instead of re-crawling.

Uses the actual failure agent with a stubbed fetcher, so no network is involved,
but the loop, the checkpoint calls and the document reconstruction are the real
implementations.
"""
from __future__ import annotations

import pytest

from core import source_checkpoints as cp
from core.crawl_context import CrawlContext, current_crawl_context
from core.web_collection import WebPage


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("RIF_CHECKPOINT_DIR", str(tmp_path / "checkpoints"))
    sources = tmp_path / "failure_sources.yaml"
    sources.write_text(
        "failure_sources:\n"
        "  user_added:\n"
        "  - name: One\n    type: website\n    url: https://x.org/one\n    focus: incidents\n"
        "  - name: Two\n    type: website\n    url: https://x.org/two\n    focus: incidents\n",
        encoding="utf-8",
    )
    return sources, tmp_path


def _run_agent(monkeypatch, sources, fetched, *, run_id="cycle-test"):
    import agents.failure_agent as failure

    class _Result:
        def __init__(self, url):
            self.pages = [WebPage(url=url, title=f"Incident {url}", text="exploit postmortem funds stolen " * 20, depth=0, parent_url=None, discovered_from="root", score=1.0)]
            self.failed_urls = []

    def fake_collect(url, **kwargs):
        fetched.append(url)
        return _Result(url)

    # imported inside the loop body, so patch it on its own module
    import core.structured_sources as structured
    monkeypatch.setattr(structured, "collect_structured_source", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(failure, "collect_source", fake_collect)
    monkeypatch.setattr(failure, "is_relevant", lambda text, area: True)
    monkeypatch.setattr(failure, "load_sources", lambda path: [
        type("S", (), {"name": "One", "url": "https://x.org/one", "type": "website", "focus": "incidents", "auto_collect": True})(),
        type("S", (), {"name": "Two", "url": "https://x.org/two", "type": "website", "focus": "incidents", "auto_collect": True})(),
    ])

    cp.current_agent_run_id.set(run_id)
    token = current_crawl_context.set(CrawlContext())
    try:
        return failure.build_auto_documents(sources)
    finally:
        current_crawl_context.reset(token)
        cp.current_agent_run_id.set(None)


def test_second_attempt_skips_sources_finished_by_the_first(monkeypatch, env):
    sources, _ = env
    first_fetched: list[str] = []
    first = _run_agent(monkeypatch, sources, first_fetched)
    assert first_fetched == ["https://x.org/one", "https://x.org/two"]
    assert len(first) == 2

    second_fetched: list[str] = []
    second = _run_agent(monkeypatch, sources, second_fetched)
    assert second_fetched == [], "a resumed run must not refetch finished sources"
    assert len(second) == 2, "documents must be restored, not lost"
    assert [d.incident_name for d in second] == [d.incident_name for d in first]
    assert [d.content for d in second] == [d.content for d in first]


def test_a_new_run_does_not_reuse_the_previous_one(monkeypatch, env):
    sources, _ = env
    _run_agent(monkeypatch, sources, [], run_id="cycle-a")
    refetched: list[str] = []
    documents = _run_agent(monkeypatch, sources, refetched, run_id="cycle-b")
    assert refetched == ["https://x.org/one", "https://x.org/two"]
    assert len(documents) == 2


def test_a_failed_source_is_retried_on_the_next_attempt(monkeypatch, env):
    sources, _ = env
    import agents.failure_agent as failure

    calls = {"n": 0}

    class _Result:
        pages = [WebPage(url="https://x.org/one", title="Incident", text="exploit postmortem funds stolen " * 20, depth=0, parent_url=None, discovered_from="root", score=1.0)]
        failed_urls: list = []

    def flaky_collect(url, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("network down")
        return _Result()

    cp.current_agent_run_id.set("cycle-test")
    import core.structured_sources as structured
    monkeypatch.setattr(structured, "collect_structured_source", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(failure, "collect_source", flaky_collect)
    monkeypatch.setattr(failure, "is_relevant", lambda text, area: True)
    monkeypatch.setattr(failure, "load_sources", lambda path: [
        type("S", (), {"name": "One", "url": "https://x.org/one", "type": "website", "focus": "incidents", "auto_collect": True})(),
    ])
    token = current_crawl_context.set(CrawlContext())
    try:
        failure.build_auto_documents(sources)          # fails for source One
        stats = cp.summary("cycle-test", "failure")
        assert stats["failed"] == 1
        documents = failure.build_auto_documents(sources)  # retries it
        assert len(documents) == 1
    finally:
        current_crawl_context.reset(token)
        cp.current_agent_run_id.set(None)
