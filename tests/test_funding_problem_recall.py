"""Funding problem extraction recall on real EU topic sentences it used to miss (2026-11-22 audit)."""
from core.problem_extraction import _is_funding_limitation, extract_problem_intelligence


def test_knowledge_need_and_worsening_harm_are_problem_statements():
    for sentence in (
        "Climate change is intensifying the frequency and severity of extreme events.",
        "Yet, more evidence is needed on how inhabitants react to and identify with their neighbourhoods.",
        "Europe's housing needs and inefficient use of the existing building stock make a compelling case for reuse.",
        "The severity of droughts in southern Europe is increasing across all emission scenarios.",
    ):
        assert _is_funding_limitation(sentence), sentence


def test_neutral_and_outcome_sentences_are_still_not_problems():
    for sentence in (
        "Improved understanding of past and present extreme events in the context of climate change.",
        "Project results are expected to contribute to all of the following expected outcomes.",
        "The frequency of reporting will be agreed with the granting authority.",
    ):
        assert not _is_funding_limitation(sentence), sentence


def test_extreme_events_topic_now_yields_its_stated_problem():
    description = (
        "Expected Outcome: Project results are expected to contribute to improved understanding of extreme events. "
        "Scope: Climate change is intensifying the frequency and severity of extreme events. Understanding and "
        "predicting extreme events and the interaction between different types of hazards is critical for building "
        "resilience and safeguarding communities. Actions are expected to draw upon multiple lines of evidence."
    )
    intel = extract_problem_intelligence(description, "Advancing understanding, modelling and prediction of extreme events",
                                         {}, allow_llm_refinement=False, research_area="ESG", agent_name="funding")
    assert intel.get("selected_problem") == "Climate change is intensifying the frequency and severity of extreme events."
