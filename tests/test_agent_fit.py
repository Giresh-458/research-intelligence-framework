"""Agent-fit scoring and same-site page tracing for the "Add source" page (offline)."""
from __future__ import annotations

from types import SimpleNamespace

from core.agent_fit import best_agents, candidate_links, fits_agent, score_agents, trace_pages


def _top(url, title, text):
    return score_agents(url, title, text)[0].agent


def test_typical_pages_score_for_the_expected_agent():
    assert _top("https://ukri.org/opportunity/", "Funding opportunities",
                "Apply for funding. Call for proposals open. Application deadline 4 March. Eligibility.") == "funding"
    assert _top("https://colosseum.com/hackathon", "Hackathon - Colosseum",
                "Global hackathons. Submission deadline. Prize pool and tracks for builders.") == "hackathon"
    assert _top("https://rekt.news/", "Rekt", "Exploit post-mortem: funds stolen via an attack vector; root cause.") == "failure"
    assert _top("https://github.com/w3c/vc-data-model", "w3c/vc-data-model",
                "Repository. Pull requests. Issues. Contributing. License.") == "opensource"
    assert _top("https://eur-lex.europa.eu/eli/reg/2023/1114/oj", "Regulation (EU) 2023/1114",
                "Regulation (EU) on markets in crypto-assets. Issuers shall comply with obligations. Supervisory authority.") == "regulation"


def test_open_source_only_scores_on_code_hosts():
    fits = {f.agent: f for f in score_agents("https://www.w3.org/TR/did-core/", "DID Core",
                                             "Open source. Issues. Pull requests. Repository. W3C Recommendation.")}
    assert fits["opensource"].score == 0


def test_article_pages_are_penalised_for_programme_agents():
    text = "Grants program and grant application lessons. Funding. Apply for funding. Request for proposals."
    article = {f.agent: f.score for f in score_agents("https://gitcoin.co/research/why-grants", "Why grants", text)}
    programme = {f.agent: f.score for f in score_agents("https://gitcoin.co/grants", "Grants", text)}
    assert programme["funding"] > article["funding"]


def test_too_little_text_is_undetermined():
    assert best_agents(score_agents("https://curve.fi/", "Curve", "Loading")) == []


def test_fits_agent_requires_absolute_and_relative_strength():
    fits = score_agents("https://example.org/", "Investor", "Our portfolio companies. Venture capital. We invest. Hackathon.")
    assert not fits_agent(fits, "hackathon")
    assert fits_agent(fits, "investment")


def test_candidate_links_prefer_agent_pages_on_the_same_site():
    html = ('<a href="/hackathon">Hackathon</a><a href="/portfolio">Portfolio</a>'
            '<a href="https://other.org/hackathon">Other site</a><a href="/login">Sign in</a>')
    links = candidate_links(html, "https://colosseum.com/", "hackathon")
    assert [link for link, _, _ in links] == ["https://colosseum.com/hackathon"]


def test_trace_pages_finds_the_better_page():
    pages = {
        "https://colosseum.com/": SimpleNamespace(final_url="https://colosseum.com/", title="Colosseum", error=None,
                                                  clean_text="Our portfolio. Venture capital. We invest. Hackathon.",
                                                  html='<a href="/hackathon">Hackathon</a>'),
        "https://colosseum.com/hackathon": SimpleNamespace(final_url="https://colosseum.com/hackathon", title="Hackathon",
                                                           error=None, html="",
                                                           clean_text="Hackathons. Submission deadline. Prize pool. Tracks."),
    }
    ranked = trace_pages("https://colosseum.com/", "hackathon", fetch=lambda url: pages[url])
    assert ranked[0].url == "https://colosseum.com/hackathon"
    assert ranked[0].score > ranked[1].score and ranked[1].note == "the page you gave"


def test_scan_site_reports_each_linked_page_with_its_own_agent():
    from core.agent_fit import scan_site

    pages = {
        "https://solana.org/": SimpleNamespace(final_url="https://solana.org/", title="The Solana Foundation", error=None,
                                               clean_text="Welcome.",
                                               html='<a href="/grants-funding">Grants and funding</a>'
                                                    '<a href="/hackathons">Hackathons</a><a href="/about">About</a>'),
        "https://solana.org/grants-funding": SimpleNamespace(final_url="https://solana.org/grants-funding", title="Grants and Funding",
                                                             error=None, html="",
                                                             clean_text="Grants program. Apply for funding. Request for proposals. Deadline."),
        "https://solana.org/hackathons": SimpleNamespace(final_url="https://solana.org/hackathons", title="Hackathons", error=None,
                                                         html="", clean_text="Global hackathons. Prize pool. Submission deadline."),
    }
    fetched = []

    def fetch(url):
        fetched.append(url)
        return pages[url]

    given, found, _notes = scan_site("https://solana.org/", fetch=fetch)
    assert given.agent is None  # "the URL you gave fits no agent"
    by_url = {f.url: f.agent for f in found}
    assert by_url["https://solana.org/grants-funding"] == "funding"
    assert by_url["https://solana.org/hackathons"] == "hackathon"
    assert "https://solana.org/about" not in fetched  # unrelated links are not crawled


def test_brand_names_and_partial_words_do_not_score():
    fits = {f.agent: f.score for f in score_agents("https://colosseum.com/companies/rekt", "Rekt", "Rekt is a portfolio company.")}
    assert fits["failure"] == 0
    invest = {f.agent: f.evidence for f in score_agents("https://ukri.org/x", "UKRI", "We fund innovation across the UK.")}
    assert not any("fund i" in e for e in invest["investment"])


def test_articles_and_case_studies_are_never_programme_suggestions():
    text = "Grants program. Grant application. Apply for funding. Request for proposals. Hackathon. Prize pool."
    for path in ("/research/why-grants", "/case-studies/gg24-retrospective", "/blog/2026/11/rounds"):
        fits = {f.agent: f.score for f in score_agents(f"https://gitcoin.co{path}", "Article", text)}
        assert fits["funding"] == 0 and fits["hackathon"] == 0, path
    assert {f.agent: f.score for f in score_agents("https://gitcoin.co/grants", "Grants", text)}["funding"] > 8


def test_domains_are_detected_only_with_enough_evidence():
    from core.agent_fit import detect_domains

    assert detect_domains("Carbon credits registry and MRV for emissions.")[0][0] == "ESG"
    assert detect_domains("We discuss settlement and reserve vaults.") == []  # generic words only
    assert detect_domains("Our platform is fast.") == []


def test_scan_findings_carry_detected_domains():
    from core.agent_fit import scan_site

    pages = {
        "https://x.org/": SimpleNamespace(final_url="https://x.org/", title="X", error=None, clean_text="Welcome.",
                                          html='<a href="/grants">Grants</a>'),
        "https://x.org/grants": SimpleNamespace(final_url="https://x.org/grants", title="Grants", error=None, html="",
                                                clean_text="Grants program. Apply for funding. Carbon credits and MRV."),
    }
    _given, found, _notes = scan_site("https://x.org/", fetch=lambda url: pages[url])
    assert found[0].agent == "funding" and found[0].domains[0][0] == "ESG"


def test_menus_and_footers_are_not_evidence_about_the_page():
    from core.agent_fit import page_text

    body = "Security roadmap. " * 30
    html = (f"<html><nav><a href='/e'>For enterprises</a> Pricing</nav><main>{body}</main>"
            "<footer>Stablecoins decentralized identity</footer><script>var grant='call for proposals'</script></html>")
    text = page_text(html, "fallback")
    assert "enterprises" not in text and "Stablecoins" not in text and "call for proposals" not in text
    assert "Security roadmap" in text
    # JavaScript-only pages keep the crawler's text instead of an empty page
    assert page_text("<html><nav>menu</nav><div id=root></div></html>", "crawler text") == "crawler text"


def test_open_source_fits_only_repository_main_pages():
    from core.agent_fit import repo_root

    assert repo_root("https://github.com/flashbots/mev-boost") == "https://github.com/flashbots/mev-boost"
    for not_repo in ("https://github.com/pricing", "https://github.com/security/advanced-security",
                     "https://github.com/flashbots/mev-boost/insights", "https://docs.github.com/en/site-policy",
                     "https://github.com/open-source/sponsors", "https://github.com/flashbots"):
        assert repo_root(not_repo) is None, not_repo
        assert next(f for f in score_agents(not_repo, "GitHub", "Pull requests. Repository. Open source.")
                    if f.agent == "opensource").score == 0


def test_scan_of_a_repository_checks_only_linked_repositories():
    from core.agent_fit import scan_site

    html = ("<a href='/pricing'>Pricing</a><a href='/enterprise'>Contact sales</a>"
            "<a href='/ethereum/builder-specs'>builder-specs</a><a href='https://docs.github.com/x'>Docs</a>")
    pages = {
        "https://github.com/flashbots/mev-boost": SimpleNamespace(
            final_url="https://github.com/flashbots/mev-boost", title="flashbots/mev-boost", error=None, html=html,
            clean_text="Repository. Pull requests. Contributing."),
        "https://github.com/ethereum/builder-specs": SimpleNamespace(
            final_url="https://github.com/ethereum/builder-specs", title="ethereum/builder-specs", error=None, html="",
            clean_text="Repository. Pull requests. Contributing. Issues."),
    }
    fetched = []

    def fetch(url):
        fetched.append(url)
        return pages[url]

    given, found, _notes = scan_site("https://github.com/flashbots/mev-boost", fetch=fetch)
    assert given.agent == "opensource"
    assert fetched == ["https://github.com/flashbots/mev-boost", "https://github.com/ethereum/builder-specs"]
    assert [(f.url, f.agent) for f in found] == [("https://github.com/ethereum/builder-specs", "opensource")]


def test_plural_phrases_count_as_evidence():
    fits = score_agents("https://x.org/grants-funding", "Grants and Funding",
                        "Requests for Proposals (RFPs) for specific ideas. Milestone-based grants. Budget. How to apply.")
    funding = next(f for f in fits if f.agent == "funding")
    assert '"rfp"' in funding.evidence and '"requests for proposals"' in funding.evidence
    assert fits_agent(fits, "funding")


def test_link_selection_tries_different_site_sections_first():
    html = ("<a href='/mechanisms/quadratic-funding'>quadratic funding</a>"
            "<a href='/mechanisms/retroactive-funding'>retroactive funding</a>"
            "<a href='/apps/arbitrum-dao-grants'>arbitrum dao grants</a>"
            "<a href='/research/state-of-funding'>state of funding</a>")
    links = [link for link, _label, _score in candidate_links(html, "https://gitcoin.co/", "funding", limit=2)]
    assert set(links) == {"https://gitcoin.co/mechanisms/quadratic-funding", "https://gitcoin.co/apps/arbitrum-dao-grants"}


def test_scan_budget_is_shared_fairly_across_agents():
    from core.agent_fit import AGENTS, _round_robin_links

    per_agent = {agent: [f"https://x.org/{agent}/one", f"https://x.org/{agent}/two"] for agent in AGENTS}
    picked = _round_robin_links(per_agent, 4)
    assert [url.split("/")[-2] for url in picked] == list(AGENTS[:4])


def test_finding_chooses_the_best_agent_that_actually_passes():
    from core.agent_fit import _finding

    # "company" scores highest from generic marketing words but has no specific
    # phrase, so it must not hide "regulation", which does pass the fit test.
    text = ("product products solution solutions platform customers partners enterprise careers use cases "
            "regulatory framework compliance")
    finding = _finding("https://x.org/regulation", "Rules", text, "test")
    assert finding.agent == "regulation"


def test_gitlab_is_not_suggested_for_open_source():
    fits = {f.agent: f.score for f in score_agents("https://gitlab.com/o/r", "o/r",
                                                    "Repository. Pull requests. Issues. License.")}
    assert fits["opensource"] == 0


def test_titles_lose_invisible_direction_marks():
    from core.agent_fit import clean_title

    assert clean_title("Bug Bounty | ⁦ethereum.org⁩ ") == "Bug Bounty | ethereum.org"
