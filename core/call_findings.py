"""What each agent found for one funding call, read only from the run's saved files.

Nothing here is generated: every item, problem sentence and reason comes from the
run folder (normalized records, the mission-relevance gate log, and the agents'
own intermediate artifacts). Used by the UI's "Open calls" cards.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# The 11 collectors plus the per-call paper search, in display order.
AGENTS: tuple[tuple[str, str], ...] = (
    ("adaptive_research", "Adaptive Research — per-call paper search"),
    ("literature", "Literature"),
    ("lab", "Lab"),
    ("company", "Company"),
    ("opensource", "Open Source"),
    ("practitioner", "Practitioner"),
    ("regulation", "Regulation"),
    ("data_availability", "Data Availability"),
    ("failure", "Failure / Incidents"),
    ("investment", "Investment"),
    ("hackathon", "Hackathon"),
    ("expert", "Expert"),
)
AGENT_LABEL = dict(AGENTS)

_PLACEHOLDER = re.compile(r"^\s*(?:no explicit problem statement found\.?|insufficient problem signal\.?)\s*$", re.I)

# Plain-language version of the gate's recorded reasons (the raw reason is kept too).
_REASONS = (
    (r"collector quality gate failed", "did not pass the collector's quality check (no specific content, e.g. a homepage or listing)"),
    (r"insufficient substantive mission overlap", "not related to this call's topic"),
    (r"only generic vocabulary overlap", "shares only general vocabulary with the call"),
    (r"domain term only|call phrase only", "shares a domain word but is about a different topic"),
    (r"technical anchors", "does not match the call's technical terms"),
    (r"without blockchain content", "not about blockchain (passing mention at most)"),
    (r"below the .* bar for a topic-listing programme", "no listed topic matched"),
    (r"same site as the funding call", "on the funder's own site and matches the call's wording"),
)


def plain_reason(reason: str) -> str:
    text = str(reason or "")
    for pattern, label in _REASONS:
        if re.search(pattern, text, re.I):
            return label
    return text or "no reason recorded"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _artifact_agents(run_root: Path, call_dir: Path) -> dict[tuple[str, str], str]:
    """(title, source_url) -> agent, from the folder each agent saved its artifact in.

    Older runs did not record the agent on rejected gate entries.
    """
    mapping: dict[tuple[str, str], str] = {}
    for root in (run_root / "intermediate", call_dir / "intermediate"):
        if not root.is_dir():
            continue
        for agent_dir in root.iterdir():
            if not agent_dir.is_dir():
                continue
            for path in agent_dir.rglob("*.md"):
                try:
                    head = path.read_text(encoding="utf-8")[:3000]
                except OSError:
                    continue
                title = re.search(r"^# Intermediate Signal: (.+)$", head, re.M)
                source = re.search(r"^- (?:source_url|source): (\S+)", head, re.M)
                if title:
                    mapping[(title.group(1).strip(), source.group(1).strip() if source else "")] = agent_dir.name
    return mapping


def collect_call_findings(run_root: Path, call_dir: Path) -> dict[str, Any]:
    """Per agent: relevant items, checked-but-not-relevant items, and totals."""
    findings: dict[str, dict[str, Any]] = {key: {"label": label, "relevant": [], "rejected": []} for key, label in AGENTS}

    payload = _read_json(call_dir / "normalized" / "records.json")
    records = payload if isinstance(payload, list) else (payload or {}).get("records", []) if isinstance(payload, dict) else []
    shown: set[tuple[str, str, str]] = set()
    for record in records:
        if not isinstance(record, dict):
            continue
        agent = str(record.get("agent_name") or "")
        if agent not in findings:
            findings[agent] = {"label": agent.replace("_", " ").title(), "relevant": [], "rejected": []}
        gate = record.get("mission_relevance") if isinstance(record.get("mission_relevance"), dict) else {}
        problem = str(record.get("problem_statement") or "").strip()
        snippets = [str(s) for s in (record.get("evidence_snippets") or []) if str(s).strip()]
        # The same paper can be posted under two DOIs (observed live on SSRN) and
        # was listed twice. Merge only when title AND quoted text both match, so
        # different works that share a title are still shown.
        title_key = " ".join(str(record.get("title") or "").casefold().split())
        if title_key and snippets:
            key = (agent, title_key, " ".join(snippets[0].casefold().split()))
            if key in shown:
                continue
            shown.add(key)
        findings[agent]["relevant"].append({
            "title": str(record.get("title") or "Untitled"),
            "url": str(record.get("source_url") or ""),
            "problem": None if (not problem or _PLACEHOLDER.match(problem)) else problem,
            "snippet": snippets[0] if snippets else None,
            "tier": gate.get("relevance_tier"),
            "similarity": gate.get("semantic_similarity"),
            "matched": list(dict.fromkeys(
                (gate.get("call_specific_phrases") or []) + (gate.get("matched_phrases") or [])
                + (gate.get("matched_title_anchors") or []) + (gate.get("domain_anchor_terms") or [])
            ))[:6],
            "reason": gate.get("reason"),
        })

    gate_log = _read_json(call_dir / "workflow" / "mission_relevance_gate.json") or {}
    details = gate_log.get("details") or [] if isinstance(gate_log, dict) else []
    mapping = None
    for item in details:
        if not isinstance(item, dict) or item.get("passed"):
            continue
        agent = str(item.get("agent_name") or "")
        if not agent:
            if mapping is None:
                mapping = _artifact_agents(run_root, call_dir)
            title, url = str(item.get("title") or "").strip(), str(item.get("source_url") or "").strip()
            agent = mapping.get((title, url)) or next((a for (t, _), a in mapping.items() if t == title), "")
        agent = agent or "unknown"
        if agent not in findings:
            findings[agent] = {"label": "Unattributed" if agent == "unknown" else agent.replace("_", " ").title(),
                               "relevant": [], "rejected": []}
        findings[agent]["rejected"].append({
            "title": str(item.get("title") or "Untitled"),
            "url": str(item.get("source_url") or ""),
            "reason": plain_reason(str(item.get("reason") or "")),
            "raw_reason": str(item.get("reason") or ""),
            "similarity": item.get("semantic_similarity"),
        })

    return {
        "agents": findings,
        "relevant_total": sum(len(v["relevant"]) for v in findings.values()),
        "rejected_total": sum(len(v["rejected"]) for v in findings.values()),
    }
