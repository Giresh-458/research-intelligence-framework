"""Check the ordering of the resume check against area/auto_collect filters.

The resume lookup must come AFTER any filter that decides whether a source is in
scope for this run. If it came first, a source filtered out of this run could be
restored from a checkpoint recorded under a different area.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# agent file -> (filter line marker, human name)
FILTERS = {
    "company_agent.py": "if area and source.area != area:",
    "expert_agent.py": "if not source.auto_collect:",
}

problems = []
for path in sorted((ROOT / "agents").glob("*_agent.py")):
    text = path.read_text(encoding="utf-8")
    resume_at = text.find("resume(_run_id")
    if resume_at == -1:
        continue
    expected = FILTERS.get(path.name)
    if expected is None:
        continue
    filter_at = text.find(expected)
    if filter_at == -1:
        problems.append(f"{path.name}: expected filter not found: {expected}")
        continue
    # Compare within the same loop: the filter must appear before the resume call.
    within_loop = text.rfind("for source in load_sources", 0, resume_at)
    filter_in_loop = text.find(expected, within_loop)
    if filter_in_loop == -1 or filter_in_loop > resume_at:
        problems.append(f"{path.name}: resume() runs before the {expected!r} filter")


def test_resume_runs_after_scope_filters():
    assert not problems, "\n".join(problems)
