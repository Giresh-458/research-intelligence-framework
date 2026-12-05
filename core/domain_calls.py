"""Open calls that match a research domain but contain no blockchain content.

These are the calls the blockchain-scope gate keeps out of the qualified set
(e.g. EU climate calls that clearly match ESG vocabulary). The UI shows them in
their own tab; they are never mixed with the qualified blockchain calls.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from core.blockchain_scope import is_about_blockchain

DOMAINS: tuple[str, ...] = ("RWA", "ESG", "ZK-IoV", "DID", "DePIN", "MEV", "Stablecoins")
# Same floor the funding agent uses to assign a focus area.
MIN_DOMAIN_SCORE = 0.30


def _section(text: str, heading: str) -> str:
    match = re.search(
        rf"^\s*##\s*{re.escape(heading)}\s*$\n(.*?)(?=^\s*##\s|\Z)", text, re.M | re.S
    )
    return match.group(1) if match else ""


def _field(text: str, name: str, default: str = "") -> str:
    match = re.search(rf"^\s*{re.escape(name)}\s*:\s*(.+?)\s*$", text, re.M)
    return match.group(1).strip() if match else default


def _raw_content(text: str) -> str:
    """The page text as stored: stop only at the Tags section, never at a `##` inside it."""
    match = re.search(
        r"^\s*##\s*Raw Content\s*$\n(.*?)(?=^\s*##\s*Tags\s*$|\Z)", text, re.M | re.S
    )
    return match.group(1) if match else text


def _eligibility(text: str) -> str:
    block = _section(text, "Requirements")
    match = re.search(
        r"^\s*Eligibility\s*:\s*(.+?)(?=^\s*(?:Geography|TRL|Required Partners)\s*:|\Z)",
        block, re.M | re.S,
    )
    return " ".join(match.group(1).split())[:600] if match else ""


def _domain_scores(text: str) -> dict[str, tuple[float, str]]:
    block = _section(text, "Domain Relevance")
    scores: dict[str, tuple[float, str]] = {}
    for match in re.finditer(
        r"-\s*\d+\.\s*([A-Za-z-]+)\s*:\s*([\d.]+)\s*(?:\((.*?)\))?", block
    ):
        domain = match.group(1)
        if domain not in DOMAINS:
            continue
        scores[domain] = (float(match.group(2)), (match.group(3) or "").strip())
    return scores


def _parse(path: Path) -> dict[str, Any] | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    title_match = re.search(r"^\s*# Grant:\s*(.+)$", text, re.M)
    if not title_match:
        return None
    title = title_match.group(1).strip()
    status = (_section(text, "Status").strip().split() or [""])[0]
    funding_body = _section(text, "Funding Body").strip().splitlines()[0].strip() if _section(text, "Funding Body").strip() else ""
    deadline = _field(_section(text, "Deadlines"), "Deadline", "Unknown")
    opening_date = _field(_section(text, "Deadlines"), "Opening Date", "Unknown")
    url = _field(text, "Source")
    raw = _raw_content(text)
    scores = _domain_scores(text)
    return {
        "title": title,
        "status": status,
        "funding_body": funding_body,
        "deadline": None if deadline.lower() in {"unknown", "none", ""} else deadline,
        "opening_date": None if opening_date.lower() in {"unknown", "none", ""} else opening_date,
        "url": url,
        "eligibility": _eligibility(text),
        "scores": scores,
        "blockchain": is_about_blockchain(title, [raw]),
        "artifact": str(path),
    }


def collect_status_calls(
    run_root: Path,
    *,
    status: str,
    blockchain: bool | None = None,
    min_score: float = MIN_DOMAIN_SCORE,
) -> list[dict[str, Any]]:
    """Calls with one status, optionally blockchain-only or non-blockchain.

    ``blockchain=False`` requires a domain match (these are the domain-only lists);
    ``blockchain=True`` includes calls whose best domain is below the floor.
    """
    funding_dir = Path(run_root) / "intermediate" / "funding"
    if not funding_dir.is_dir():
        return []
    calls: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for path in sorted(funding_dir.rglob("*.md")):
        parsed = _parse(path)
        if parsed is None or parsed["status"] != status:
            continue
        if blockchain is not None and parsed["blockchain"] != blockchain:
            continue
        ranked = sorted(
            ((domain, score, evidence) for domain, (score, evidence) in parsed["scores"].items()
             if score >= min_score),
            key=lambda item: -item[1],
        )
        if blockchain is False and not ranked:
            continue
        domain, score, evidence = ranked[0] if ranked else (None, 0.0, "")
        key = (parsed["url"], parsed["title"])
        if key in seen:
            continue
        seen.add(key)
        calls.append({
            "title": parsed["title"],
            "status": parsed["status"],
            "funding_body": parsed["funding_body"],
            "deadline": parsed["deadline"],
            "opening_date": parsed["opening_date"],
            "url": parsed["url"],
            "eligibility": parsed["eligibility"],
            "domain": domain,
            "domain_score": round(score, 3),
            "domain_evidence": evidence,
            "blockchain": parsed["blockchain"],
            "source_artifact": parsed["artifact"],
        })
    calls.sort(key=lambda c: (c["domain"] or "~", str(c["deadline"] or "9999")))
    return calls


def _read_json(path: Path) -> Any:
    try:
        import json

        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def collect_other_blockchain(run_root: Path, *, qualified_urls: set[str]) -> list[dict[str, Any]]:
    """Open blockchain calls that did not qualify, with their recorded reason.

    These are blockchain-related and currently open, but failed the research,
    eligibility or verifiability gates. They are shown as "other" context only.
    """
    summary = _read_json(Path(run_root) / "workflow" / "pipeline_summary.json") or {}
    reasons: dict[str, str] = {}
    for key in ("rejected_at_selection", "rejected_non_research", "rejected_unverified_research_context"):
        for item in summary.get(key) or []:
            if not isinstance(item, dict):
                continue
            call = item.get("call") if isinstance(item.get("call"), dict) else item
            reason = "; ".join(str(value) for value in (item.get("reasons") or []))
            url = str(call.get("source_url") or "").rstrip("/")
            title = str(call.get("title") or "")
            if url:
                reasons[url] = reason
            if title:
                reasons[title] = reason

    qualified = {url.rstrip("/") for url in qualified_urls if url}
    other: list[dict[str, Any]] = []
    for call in collect_status_calls(run_root, status="OPEN_CALL", blockchain=True):
        key = (call.get("url") or "").rstrip("/")
        if key and key in qualified:
            continue
        call = dict(call)
        call["reason"] = reasons.get(key) or reasons.get(call["title"]) or "not qualified"
        other.append(call)
    return other


def collect_domain_calls(run_root: Path, *, min_score: float = MIN_DOMAIN_SCORE) -> dict[str, Any]:
    """Open, non-blockchain calls per domain, from this run's funding artifacts."""
    calls = collect_status_calls(run_root, status="OPEN_CALL", blockchain=False, min_score=min_score)
    by_domain: dict[str, list[dict[str, Any]]] = {domain: [] for domain in DOMAINS}
    for call in calls:
        by_domain[call["domain"]].append(call)
    return {
        "calls": calls,
        "by_domain": {d: items for d, items in by_domain.items() if items},
        "counts": {d: len(items) for d, items in by_domain.items() if items},
        "total": len(calls),
    }
