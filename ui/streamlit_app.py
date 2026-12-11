"""Streamlit UI for the Research Intelligence Framework.

Run with:
    streamlit run ui/streamlit_app.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent

try:  # API keys (e.g. OPENALEX_API_KEY) from the project's git-ignored .env
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")
except ImportError:  # python-dotenv is a declared dependency; tolerate absence
    pass
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))



def get_project_root() -> Path:
    return PROJECT_ROOT


def read_json_file(path: Path) -> Any | None:
    try:
        import json

        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError:
        return None
    except ValueError:
        return None


def latest_pipeline_runs(limit: int = 10) -> list[Path]:
    root = get_project_root() / "outputs" / "pipeline_run"
    if root.exists():
        # Cycles are the current layout; older single runs are still readable.
        cycles = sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith("cycle-")),
                        key=lambda p: p.name, reverse=True)
        runs = cycles or sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
        if runs:
            return runs[:limit]
    # Hosted deployments ship a committed snapshot instead of local outputs.
    snapshot = get_project_root() / "ui_snapshot" / "latest"
    if not snapshot.is_dir():
        return []
    runs = [snapshot]
    archive = get_project_root() / "ui_snapshot" / "cycles"
    if archive.is_dir():
        runs.extend(sorted((path for path in archive.iterdir() if path.is_dir()),
                           key=lambda path: path.name, reverse=True))
    return runs[:limit]


def _run_cycle_status(run_root: Path) -> str:
    payload = read_json_file(run_root / "workflow" / "cycle_state.json")
    return str(payload.get("status") or "") if isinstance(payload, dict) else ""


def _run_has_calls(run_root: Path) -> bool:
    selection = read_json_file(run_root / "workflow" / "funding_selection.json")
    if isinstance(selection, dict) and selection.get("selected"):
        return True
    calls_dir = run_root / "calls"
    return calls_dir.is_dir() and any(path.is_dir() for path in calls_dir.iterdir())


def calls_run_root() -> Path | None:
    """Newest finished run: a running cycle keeps the previous calls on screen."""
    runs = latest_pipeline_runs(10)
    for run in runs:
        status = _run_cycle_status(run)
        if status in {"", "completed"} and _run_has_calls(run):
            return run
    return runs[0] if runs else None


_CARD_CSS = """
<style>
.rif-chips {display:flex; gap:.4rem; flex-wrap:wrap; margin-bottom:.35rem;}
.rif-chip {font-size:.72rem; font-weight:600; padding:.12rem .55rem; border-radius:999px;
           border:1px solid rgba(128,128,128,.35); opacity:.9;}
.rif-chip.rif-soon {border-color:#d9534f; color:#d9534f;}
.rif-chip.rif-ok {border-color:#2e9d6b; color:#2e9d6b;}
.rif-title {font-size:1.05rem; font-weight:650; line-height:1.35; margin:.1rem 0 .2rem 0;
             display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden;
             min-height:calc(1.05rem * 1.35 * 3);}
.rif-sub {font-size:.8rem; opacity:.65; margin-bottom:.5rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
.rif-row {font-size:.86rem; margin:.15rem 0;}
.rif-problem {font-size:.84rem; line-height:1.5; opacity:.85; border-left:3px solid rgba(128,128,128,.35);
              padding-left:.6rem; margin:.55rem 0 .4rem 0;
              display:-webkit-box; -webkit-line-clamp:4; -webkit-box-orient:vertical; overflow:hidden;
              min-height:calc(.84rem * 1.5 * 4);}
.rif-stats {display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:.8rem; margin:.4rem 0 1rem 0;}
.rif-stat {border:1px solid rgba(128,128,128,.25); border-radius:.6rem; padding:.7rem .9rem;}
.rif-stat-label {font-size:.75rem; opacity:.65; text-transform:uppercase; letter-spacing:.03em;}
.rif-stat-value {font-size:1.45rem; font-weight:650; margin-top:.15rem; white-space:nowrap;}
.rif-stat-sub {font-size:.78rem; opacity:.65; min-height:1rem;}
.rif-flow {border:1px solid rgba(128,128,128,.25); border-radius:.8rem; padding:1rem 1.1rem; margin:.5rem 0 1.1rem 0;}
.rif-flow-head {font-size:.78rem; opacity:.7; text-align:center; margin-bottom:.75rem;}
.rif-flow-stack {display:flex; flex-direction:column; align-items:center; gap:0;}
.rif-connector {width:2px; height:14px; background:rgba(128,128,128,.45);}
.rif-node {min-width:230px; max-width:520px; border:1px solid rgba(128,128,128,.35); border-radius:.55rem;
           padding:.45rem .8rem; text-align:center; background:rgba(128,128,128,.04);}
.rif-node-name {font-size:.86rem; font-weight:600; line-height:1.25;}
.rif-node-meta {font-size:.72rem; opacity:.75; margin-top:.15rem; line-height:1.35;}
.rif-node.rif-done {border-color:#2e9d6b; background:rgba(46,157,107,.10);}
.rif-node.rif-done .rif-node-name::before {content:"✓ "; color:#2e9d6b; font-weight:700;}
.rif-node.rif-running {border-color:#2f6fed; background:rgba(47,111,237,.10); animation:rif-pulse 1.5s ease-in-out infinite;}
.rif-node.rif-running .rif-node-name::before {content:"● "; color:#2f6fed;}
.rif-node.rif-pending {opacity:.6;}
.rif-node.rif-pending .rif-node-name::before {content:"○ "; opacity:.7;}
.rif-node.rif-failed {border-color:#d9534f; background:rgba(217,83,79,.10);}
.rif-node.rif-failed .rif-node-name::before {content:"! "; color:#d9534f; font-weight:700;}
.rif-node.rif-skipped {border-style:dashed; opacity:.55;}
.rif-node.rif-skipped .rif-node-name::before {content:"○ "; opacity:.7;}
.rif-group {width:100%; max-width:1000px; border:1px solid rgba(128,128,128,.3); border-radius:.6rem;
            padding:.55rem .65rem .7rem 0.65rem; background:rgba(128,128,128,.03);}
.rif-group.rif-done {border-color:#2e9d6b;}
.rif-group.rif-running {border-color:#2f6fed; animation:rif-pulse 1.5s ease-in-out infinite;}
.rif-group.rif-failed {border-color:#d9534f;}
.rif-group-title {font-size:.78rem; opacity:.7; text-align:center; margin-bottom:.45rem;}
.rif-fan {display:grid; grid-template-columns:repeat(auto-fit, minmax(145px, 1fr)); gap:.4rem;}
.rif-fan .rif-node {min-width:0; max-width:none; padding:.35rem .45rem;}
.rif-fan .rif-node-name {font-size:.78rem;}
.rif-fan .rif-node-meta {font-size:.68rem;}
@keyframes rif-pulse {0%,100% {box-shadow:0 0 0 0 rgba(47,111,237,0);} 50% {box-shadow:0 0 0 4px rgba(47,111,237,.18);}}
@media (max-width: 800px) {.rif-stats {grid-template-columns:repeat(2, minmax(0, 1fr));} .rif-node {min-width:170px;}}
</style>
"""

_REASON_TEXT = (
    ("research intent", "Not research funding (innovation, coordination or procurement action)"),
    ("source-grounded research problem", "No research problem stated in the official text"),
    ("research-context confidence", "No research problem stated in the official text"),
    ("domain-specific evidence", "Outside the 7 research domains"),
    ("requires a direct", "Outside the 7 research domains"),
    ("eligibility", "Eligibility not stated on the source"),
    ("verified individual call", "Could not be verified as an individual open call"),
    ("currently open", "Could not be verified as open"),
)


def _plain_reason(reasons: list[str]) -> str:
    text = " ".join(str(r) for r in reasons or []).casefold()
    for needle, label in _REASON_TEXT:
        if needle in text:
            return label
    return str((reasons or ["Did not qualify"])[0])


def _days_left(deadline: str | None) -> int | None:
    from datetime import date

    try:
        return (date.fromisoformat(str(deadline)[:10]) - date.today()).days
    except (TypeError, ValueError):
        return None


def collect_open_calls(run_root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Qualified open calls (one per call folder) and the other open calls with reasons."""
    qualified: list[dict[str, Any]] = []
    others: dict[str, dict[str, Any]] = {}
    for call_dir in sorted((run_root / "calls").glob("*")):
        payload = read_json_file(call_dir / "workflow" / "selected_funding_call.json") or {}
        selected = payload.get("selected") if isinstance(payload, dict) else None
        if isinstance(selected, dict):
            qualified.append({**selected, "_call_dir": str(call_dir), "_run_root": str(run_root)})
        for item in (payload.get("rejected_alternatives") or []) if isinstance(payload, dict) else []:
            if isinstance(item, dict) and item.get("status") == "OPEN_CALL":
                others.setdefault(str(item.get("title")), item)
    # The run summary keeps two more groups of rejected open calls.
    summary = read_json_file(run_root / "workflow" / "pipeline_summary.json") or {}
    for key, fallback in (("rejected_non_research", ["research intent is not verified as research"]),
                          ("rejected_unverified_research_context", ["missing source-grounded research problem signal"])):
        for entry in (summary.get(key) or []) if isinstance(summary, dict) else []:
            call = entry.get("call") if isinstance(entry, dict) else None
            if isinstance(call, dict) and call.get("status") == "OPEN_CALL":
                others.setdefault(str(call.get("title")), {
                    "title": call.get("title"), "status": call.get("status"), "source_url": call.get("source_url"),
                    "reasons": entry.get("reasons") or fallback,
                })
    qualified_titles = {str(c.get("title")) for c in qualified}
    qualified.sort(key=lambda c: str(c.get("deadline") or "9999"))
    rest = [o for t, o in others.items() if t not in qualified_titles]
    rest.sort(key=lambda o: str(o.get("title") or ""))
    return qualified, rest


_ELIGIBILITY_HEADINGS = (
    (r"Topic-specific eligibility conditions:\s*", "Topic-specific conditions"),
    (r"Annex B of the Work Programme General Annexes \(cited for eligibility by the topic conditions\):\s*",
     "General eligibility (Annex B)"),
)


_ABBREVIATIONS = {"st", "no", "nr", "art", "e.g", "i.e", "etc", "vs", "mr", "dr", "co", "ltd", "inc"}


def _sentence_breaks(text: str):
    """Positions where a sentence ends (". X" / "; X"), ignoring abbreviations like "St."."""
    import re

    for match in re.finditer(r"[.;](\s+)(?=[A-Z])", text):
        word = re.search(r"([A-Za-z.]+)$", text[:match.start()])
        if match.group(0)[0] == "." and word and (word.group(1).casefold() in _ABBREVIATIONS or len(word.group(1)) == 1):
            continue
        yield match


def _split_sentences(text: str) -> list[str]:
    text = text.strip()
    parts, start = [], 0
    for match in _sentence_breaks(text):
        parts.append(text[start:match.start() + 1])
        start = match.end()
    parts.append(text[start:])
    return [part.strip() for part in parts if part.strip()]


def eligibility_bullets(text: str) -> list[tuple[str | None, list[tuple[str, list[str]]]]]:
    """Structure official eligibility text into (heading, [(bullet, [sub-bullets])]).

    Wording is kept verbatim; only layout changes: known section labels become
    headings, sentences become bullets and "–"-introduced list items sub-bullets.
    """
    import re

    pattern = "|".join(f"(?:{p})" for p, _ in _ELIGIBILITY_HEADINGS)
    sections: list[tuple[str | None, str]] = []
    position, heading = 0, None
    for match in re.finditer(pattern, text or ""):
        if text[position:match.start()].strip():
            sections.append((heading, text[position:match.start()]))
        heading = next(label for p, label in _ELIGIBILITY_HEADINGS if re.fullmatch(p, match.group(0)))
        position = match.end()
    if (text or "")[position:].strip():
        sections.append((heading, text[position:]))

    structured = []
    for heading, body in sections:
        pieces = re.split(r"\s+[–—]\s+", body.strip())
        bullets: list[tuple[str, list[str]]] = [(s, []) for s in _split_sentences(pieces[0])]
        for item in pieces[1:]:
            end = next((m for m in _sentence_breaks(item) if m.group(0)[0] == "."), None)
            sub, rest = (item[:end.start() + 1], item[end.end():]) if end else (item, "")
            if not bullets:
                bullets.append(("", []))
            bullets[-1][1].append(sub.strip())
            bullets.extend((s, []) for s in _split_sentences(rest))
        structured.append((heading, bullets))
    return structured


def eligibility_markdown(text: str) -> str:
    def esc(value: str) -> str:
        return value.replace("\\", "\\\\").replace("*", "\\*").replace("_", "\\_").replace("`", "\\`")

    lines: list[str] = []
    for heading, bullets in eligibility_bullets(text):
        if heading:
            lines.append(f"**{heading}**")
        for bullet, subs in bullets:
            if bullet:
                lines.append(f"- {esc(bullet)}")
            for sub in subs:
                lines.append(f"    - {esc(sub)}")
        lines.append("")
    return "\n".join(lines).strip()


def pretty_date(value: str | None) -> str:
    from datetime import date

    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d %b %Y").lstrip("0")
    except (TypeError, ValueError):
        return str(value or "not stated")


def _money(amount: str) -> str:
    number = float(amount.replace(",", ""))
    if number >= 1_000_000:
        text = f"{number / 1_000_000:.1f}".rstrip("0").rstrip(".")
        return f"{text}M"
    if number >= 1_000:
        return f"{number / 1_000:.0f}K"
    return f"{number:.0f}"


def pretty_budget(text: str | None) -> str:
    """Compact EU budget line, e.g. "€60M total · €10M per project · 6 grants"; raw text otherwise."""
    import re

    raw = str(text or "").strip()
    if not raw:
        return "not stated"
    parts = []
    symbol = "€" if "EUR" in raw else ""
    total = re.search(r"topic budget [A-Z]{3}\s*([\d,]+)", raw)
    per = re.search(r"per project [A-Z]{3}\s*([\d,]+)(?:\s*-\s*([\d,]+))?", raw)
    grants = re.search(r"expected grants\s*(\d+)", raw)
    if total:
        parts.append(f"{symbol}{_money(total.group(1))} total")
    if per:
        low = _money(per.group(1))
        parts.append(f"{symbol}{low}–{_money(per.group(2))} per project" if per.group(2) else f"{symbol}{low} per project")
    if grants:
        parts.append(f"{grants.group(1)} grants")
    return " · ".join(parts) if parts else raw


def pretty_scan_time(run_name: str) -> str:
    from datetime import UTC, datetime

    try:
        # Run IDs are UTC timestamps (run_pipeline.create_unique_pipeline_run_root); show local time.
        stamp = datetime.strptime(run_name[:15], "%Y%m%d-%H%M%S").replace(tzinfo=UTC).astimezone()
        return stamp.strftime("%d %b %Y, %H:%M").lstrip("0")
    except ValueError:
        return run_name


def _short_elapsed(seconds: float | None) -> str:
    if seconds is None:
        return ""
    total = max(int(seconds), 0)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _ago_text(seconds: float) -> str:
    total = max(int(seconds), 0)
    if total < 60:
        return f"{total}s ago"
    if total < 3600:
        return f"{total // 60}m ago"
    return f"{total // 3600}h {(total % 3600) // 60}m ago"


def _flow_node(label: str, status: str, meta: str = "") -> str:
    import html

    meta_html = f'<div class="rif-node-meta">{html.escape(meta)}</div>' if meta else ""
    return (
        f'<div class="rif-node rif-{html.escape(status)}">'
        f'<div class="rif-node-name">{html.escape(label)}</div>{meta_html}</div>'
    )


def _workflow_html(data: Any, *, now: Any = None) -> str:
    """Branching pipeline diagram for one progress document (pure, testable)."""
    import html
    from datetime import UTC, datetime

    from core.pipeline_progress import AGENTS, STAGES, stage_elapsed

    if not isinstance(data, dict):
        return ""
    if not isinstance(data.get("stages"), list) or not data["stages"]:
        return ""
    stages = {str(item.get("id")): item for item in (data.get("stages") or []) if isinstance(item, dict)}
    agents = [item for item in (data.get("agents") or []) if isinstance(item, dict)]
    now = now or datetime.now(UTC)
    updated_clock = ""
    try:
        updated = datetime.fromisoformat(str(data.get("updated_at")).replace("Z", "+00:00"))
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=UTC)
        updated_clock = updated.astimezone().strftime("%H:%M")
        age = max((now - updated).total_seconds(), 0.0)
    except (TypeError, ValueError):
        age = None
    active = data.get("status") == "running" and age is not None and age <= 900

    def node(stage_id: str, label: str | None = None) -> str:
        stage = stages.get(stage_id) or {}
        status = str(stage.get("status") or "pending")
        if status == "running" and not active:
            status = "pending"
        detail = str(stage.get("detail") or "")
        if status in {"done", "failed"}:
            elapsed = _short_elapsed(stage_elapsed(stage)) if stage else ""
            meta = " · ".join(part for part in (elapsed, detail) if part)
        else:
            meta = detail or ("running" if status == "running" else "")
        name = label or str(stage.get("label") or dict(STAGES).get(stage_id, stage_id))
        return _flow_node(name, status, meta)

    started = ""
    try:
        stamp = datetime.fromisoformat(str(data.get("started_at")).replace("Z", "+00:00"))
        started = stamp.astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        pass
    run_id = str(data.get("run_id") or "")
    state = str(data.get("status") or "running")
    if age is None:
        head = f"Run {run_id} · no active run — last update time unknown"
    elif state == "running" and active:
        head = f"Run {run_id} · started {started or '—'} · running · updated {_ago_text(age)}"
    elif state == "running":
        head = f"Run {run_id} · no active run — last update {updated_clock or '—'} ({_ago_text(age)})"
    else:
        head = f"Run {run_id} · {state} · updated {_ago_text(age)}"
    detail = str(data.get("detail") or "").strip()
    if detail and state != "running":
        head += f" · {detail}"

    parts = [
        '<div class="rif-flow">',
        f'<div class="rif-flow-head">{html.escape(head)}</div>',
        '<div class="rif-flow-stack">',
        node("funding"),
        '<div class="rif-connector"></div>',
        node("call_gate"),
    ]

    stopped_at = str(data.get("stopped_at") or "")
    if stopped_at in {"funding", "call_gate"}:
        parts.append('<div class="rif-connector"></div>')
        label = "No valid call — stopped" if stopped_at == "call_gate" else "No funding — stopped"
        parts.append(_flow_node(label, "skipped", detail or str((stages.get(stopped_at) or {}).get("detail") or "")))
    else:
        collection = stages.get("collection") or {}
        collection_status = str(collection.get("status") or "pending")
        if collection_status == "running" and not active:
            collection_status = "pending"
        rendered_agents = []
        finished = 0
        for name, label in AGENTS:
            agent = next((item for item in agents if str(item.get("name")) == name), None) or {}
            status = str(agent.get("status") or "pending")
            if status == "pending" and collection_status in {"done", "failed"}:
                status = "skipped"
            if status == "running" and not active:
                status = "pending"
            if status == "done":
                finished += 1
                kept = int(agent.get("kept") or 0)
                done_n = int(agent.get("sources_done") or 0)
                total_n = int(agent.get("sources_total") or 0)
                meta = f"kept {kept}"
                # sources_done counts pages read (crawling follows links), so it
                # can exceed the number of configured sources.
                pages = f"{done_n} page{'' if done_n == 1 else 's'}"
                sources = f"{total_n} source{'' if total_n == 1 else 's'}"
                if done_n and total_n:
                    meta += f" · {pages} from {sources}"
                elif done_n:
                    meta += f" · {pages}"
                elif total_n:
                    meta += f" · {sources}"
            elif status == "running":
                done_n = int(agent.get("sources_done") or 0)
                total_n = int(agent.get("sources_total") or 0)
                meta = f"{done_n}/{total_n} sources" if total_n else "collecting…"
            elif status == "failed":
                meta = str(agent.get("reason") or "failed")[:140]
            elif status == "skipped":
                meta = "not run"
            else:
                meta = "not started"
            rendered_agents.append(_flow_node(label, status, meta))
        group_title = f"Collector agents · {finished}/{len(AGENTS)} finished"
        if collection.get("detail"):
            group_title += f" · {collection['detail']}"
        parts.append('<div class="rif-connector"></div>')
        parts.append(
            f'<div class="rif-group rif-{html.escape(collection_status)}">'
            f'<div class="rif-group-title">{html.escape(group_title)}</div>'
            f'<div class="rif-fan">{"".join(rendered_agents)}</div></div>'
        )
        for stage_id in ("relevance_gate", "synthesis", "ideas", "proposals"):
            parts.append('<div class="rif-connector"></div>')
            parts.append(node(stage_id))

    parts.extend(["</div>", "</div>"])
    return "".join(parts)


def _github_progress_config() -> tuple[str, str, str] | None:
    """Repo, branch and token for reading the live snapshot straight from GitHub."""
    try:
        repo = str(st.secrets.get("RIF_SOURCES_REPO") or "").strip()
        branch = str(st.secrets.get("RIF_SOURCES_BRANCH") or "main").strip()
        token = str(st.secrets.get("RIF_GITHUB_TOKEN") or st.secrets.get("GITHUB_TOKEN") or "").strip()
    except Exception:
        return None
    if not repo or not token:
        return None
    return repo, branch, token


@st.cache_data(ttl=5, show_spinner=False)
def _fetch_progress(repo: str, branch: str, token: str) -> dict[str, Any] | None:
    """Newest committed progress document, without waiting for a redeploy."""
    import requests

    url = f"https://api.github.com/repos/{repo}/contents/ui_snapshot/latest/workflow/pipeline_progress.json"
    try:
        response = requests.get(
            url,
            params={"ref": branch},
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.raw"},
            timeout=8,
        )
    except requests.RequestException:
        return None
    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _progress_document(run_root: Path) -> Any:
    config = _github_progress_config()
    if config is not None:
        remote = _fetch_progress(*config)
        if remote is not None:
            return remote
    from core.pipeline_progress import load_progress

    return load_progress(run_root / "workflow")


@st.fragment(run_every="1s")
def render_pipeline_workflow(run_root: Path) -> None:
    """Redraw the diagram once a second from the freshest snapshot available."""
    markup = _workflow_html(_progress_document(run_root))
    if markup:
        st.markdown(markup, unsafe_allow_html=True)


def _relevance_note(item: dict[str, Any]) -> str:
    """Why the gate kept this item, from the recorded decision only."""
    parts = []
    if item.get("matched"):
        parts.append("matches " + ", ".join(f"“{m}”" for m in item["matched"][:4]))
    if isinstance(item.get("similarity"), (int, float)):
        parts.append(f"meaning similarity {item['similarity']:.2f} (threshold 0.45)")
    return "; ".join(parts) or str(item.get("reason") or "")


def render_call_findings(run_root: Path, call_dir: Path) -> None:
    """What the other agents found for this grant: useful items first, audit trail folded away."""
    from core.call_findings import collect_call_findings

    findings = collect_call_findings(run_root, call_dir)
    agents = findings["agents"]
    useful = {key: data for key, data in agents.items() if data["relevant"]}
    checked_only = {key: data for key, data in agents.items() if not data["relevant"] and data["rejected"]}
    silent = {key: data for key, data in agents.items() if not data["relevant"] and not data["rejected"]}
    title = (f"What the other agents found for this grant — {findings['relevant_total']} useful · "
             f"{findings['rejected_total']} checked")
    with st.expander(title):
        st.caption("Only items that passed this call's relevance gate are listed per agent. Titles, links and "
                   "quoted text come from the sources; the reasons are the recorded gate decisions.")
        if not useful:
            st.info("No other agent found evidence that passes the gate for this grant.")
        for agent, data in useful.items():
            count = len(data["relevant"])
            st.markdown(f"**{data['label']}** · {count} item{'s' if count != 1 else ''} related to this grant")
            for item in data["relevant"]:
                link = f"[{item['title']}]({item['url']})" if item["url"] else item["title"]
                lines = [f"- {link}"]
                lines.append(f"    - Problem stated by the source: “{item['problem']}”" if item["problem"]
                             else "    - The source states no specific problem.")
                if item["snippet"] and item["snippet"] != item["problem"]:
                    lines.append(f"    - Evidence: “{item['snippet'][:300]}{'…' if len(item['snippet']) > 300 else ''}”")
                lines.append(f"    - Why it was kept: {_relevance_note(item)}")
                st.markdown("\n".join(lines))
        if checked_only:
            st.caption("Checked, nothing related: " + ", ".join(
                f"{data['label']} ({len(data['rejected'])})" for data in checked_only.values()) + ".")
        if silent:
            st.caption("Nothing collected for this grant: " + ", ".join(
                data["label"] for data in silent.values()) + ".")
        if findings["rejected_total"]:
            with st.expander(f"Checked and not used ({findings['rejected_total']}) — full audit trail"):
                for agent, data in agents.items():
                    if not data["rejected"]:
                        continue
                    st.markdown(f"**{data['label']}** ({len(data['rejected'])})")
                    for item in data["rejected"]:
                        link = f"[{item['title']}]({item['url']})" if item.get("url") else item["title"]
                        st.markdown(f"- {link} — {item['reason']}")


def render_call_card(call: dict[str, Any]) -> None:
    import html

    rc = call.get("research_context") if isinstance(call.get("research_context"), dict) else {}
    days = _days_left(call.get("deadline"))
    chips = [f'<span class="rif-chip">{html.escape(str(call.get("research_area") or call.get("focus_area") or "Unscoped"))}</span>']
    if days is not None:
        cls = "rif-soon" if days <= 30 else "rif-ok"
        chips.append(f'<span class="rif-chip {cls}">{days} days left</span>')
    problem = (rc.get("inferred_challenges") or [None])[0]
    body = (
        f'<div class="rif-chips">{"".join(chips)}</div>'
        f'<div class="rif-title" title="{html.escape(str(call.get("title") or ""))}">{html.escape(str(call.get("title") or "Untitled call"))}</div>'
        f'<div class="rif-sub">{html.escape(str(call.get("call_id") or ""))} · {html.escape(str(call.get("funding_body") or ""))}</div>'
        f'<div class="rif-row"><b>Deadline</b> {html.escape(pretty_date(call.get("deadline")))}</div>'
        f'<div class="rif-row" title="{html.escape(str(call.get("funding_amount") or ""))}"><b>Budget</b> '
        f'{html.escape(pretty_budget(call.get("funding_amount")))}</div>'
    )
    # Always reserve the problem block so cards in a row line up.
    body += (f'<div class="rif-problem" title="{html.escape(str(problem))}">{html.escape(str(problem))}</div>'
             if problem else '<div class="rif-problem">No problem statement extracted.</div>')
    with st.container(border=True):
        st.markdown(body, unsafe_allow_html=True)
        if call.get("eligibility"):
            with st.expander("Eligibility"):
                st.markdown(eligibility_markdown(str(call["eligibility"])))
        links = st.columns(2)
        if call.get("application_url"):
            links[0].link_button("Apply", str(call["application_url"]), width="stretch")
        if call.get("source_url"):
            links[1].link_button("Official page", str(call["source_url"]), width="stretch")
        if call.get("_call_dir"):
            render_call_findings(Path(call["_run_root"]), Path(call["_call_dir"]))


_DOMAIN_ORDER = ("RWA", "ESG", "ZK-IoV", "DID", "DePIN", "MEV", "Stablecoins")


def _call_domain(call: dict[str, Any]) -> str | None:
    for key in ("focus_area", "research_area"):
        value = str(call.get(key) or "").strip()
        if value in _DOMAIN_ORDER:
            return value
    return None


def _search_text(*parts: Any) -> str:
    return " ".join(str(part or "") for part in parts).casefold()


def _matches_domain(call: dict[str, Any], choice: str, *, rich: bool) -> bool:
    if choice == "All domains":
        return True
    domain = _call_domain(call) if rich else call.get("domain")
    return domain == choice


def _matches_query(call: dict[str, Any], needle: str, *, rich: bool) -> bool:
    if not needle:
        return True
    text = _search_text(
        call.get("title"), call.get("call_id"), call.get("research_area"),
        call.get("focus_area"), call.get("funding_body"), call.get("domain"),
    )
    if rich:
        text += " " + _search_text(*((call.get("research_context") or {}).get("inferred_challenges") or []))
    return needle in text


def _render_domain_card(call: dict[str, Any], *, upcoming: bool = False) -> None:
    with st.container(border=True):
        st.markdown(f"**{call['title']}**")
        meta = " · ".join(
            part for part in (
                call.get("funding_body"),
                f"deadline {pretty_date(call.get('deadline'))}" if call.get("deadline") else "",
            ) if part
        )
        if meta:
            st.caption(meta)
        prefix = "Upcoming" if upcoming else "Domain"
        evidence = f"{prefix}: {call['domain']} {call['domain_score']:.2f} · no blockchain content"
        if call.get("domain_evidence"):
            evidence += f" ({call['domain_evidence']})"
        st.caption(evidence)
        if call.get("eligibility"):
            with st.expander("Eligibility"):
                st.markdown(eligibility_markdown(call["eligibility"]))
        if call.get("url"):
            st.link_button("Official page", call["url"])


def _render_upcoming_card(call: dict[str, Any]) -> None:
    with st.container(border=True):
        st.markdown(f"**{call['title']}**")
        meta = " · ".join(
            part for part in (
                call.get("funding_body"),
                f"opens {pretty_date(call.get('opening_date'))}" if call.get("opening_date") else "",
                f"deadline {pretty_date(call.get('deadline'))}" if call.get("deadline") else "",
            ) if part
        )
        if meta:
            st.caption(meta)
        if call.get("domain"):
            evidence = f"Upcoming · blockchain · domain {call['domain']} {call['domain_score']:.2f}"
            if call.get("domain_evidence"):
                evidence += f" ({call['domain_evidence']})"
        else:
            evidence = "Upcoming · blockchain · no domain evidence"
        st.caption(evidence)
        if call.get("eligibility"):
            with st.expander("Eligibility"):
                st.markdown(eligibility_markdown(call["eligibility"]))
        if call.get("url"):
            st.link_button("Official page", call["url"])


def _render_other_blockchain_card(call: dict[str, Any]) -> None:
    with st.container(border=True):
        st.markdown(f"**{call['title']}**")
        meta = " · ".join(
            part for part in (
                call.get("funding_body"),
                f"deadline {pretty_date(call.get('deadline'))}" if call.get("deadline") else "",
            ) if part
        )
        if meta:
            st.caption(meta)
        domain_bit = f" · domain {call['domain']} {call['domain_score']:.2f}" if call.get("domain") else ""
        st.caption(f"Other · blockchain · not qualified{domain_bit}")
        st.caption(f"Why not qualified: {call.get('reason') or 'not qualified'}")
        if call.get("eligibility"):
            with st.expander("Eligibility"):
                st.markdown(eligibility_markdown(call["eligibility"]))
        if call.get("url"):
            st.link_button("Official page", call["url"])


def _render_filters(prefix: str, default_blockchain_only: bool) -> tuple[bool, str, str]:
    columns = st.columns([2, 2, 4])
    blockchain_only = columns[0].checkbox(
        "Only blockchain-related", value=default_blockchain_only, key=f"{prefix}_bc_only",
        help="Uncheck to also show calls that match a domain but contain no blockchain content.",
    )
    domain_choice = columns[1].selectbox(
        "Domain", ("All domains", *_DOMAIN_ORDER), index=0, key=f"{prefix}_domain"
    )
    query = st.text_input(
        "Search", placeholder="Search by title, funder or topic", label_visibility="collapsed",
        key=f"{prefix}_search",
    )
    return blockchain_only, domain_choice, query.strip().casefold()


def _render_status_view(
    *,
    run_root: Path,
    prefix: str,
    blockchain_calls: list[dict[str, Any]],
    domain_calls: list[dict[str, Any]],
    other_blockchain: list[dict[str, Any]] | None,
    others: list[dict[str, Any]],
    default_blockchain_only: bool,
    rich: bool,
    bc_label: str,
    dc_label: str,
    bc_stat: str,
    dc_stat: str,
    empty_status: str,
) -> None:
    import html

    blockchain_only, domain_choice, needle = _render_filters(prefix, default_blockchain_only)
    bc = [
        call for call in blockchain_calls
        if _matches_domain(call, domain_choice, rich=rich) and _matches_query(call, needle, rich=rich)
    ]
    dc = [] if blockchain_only else [
        call for call in domain_calls
        if _matches_domain(call, domain_choice, rich=False) and _matches_query(call, needle, rich=False)
    ]
    ob = [
        call for call in (other_blockchain or [])
        if _matches_domain(call, domain_choice, rich=False) and _matches_query(call, needle, rich=False)
    ]

    scan = pretty_scan_time(run_root.name)
    scan_day, _, scan_hour = scan.partition(", ")
    stats = [
        (bc_stat, str(len(bc)), "blockchain content"),
        (dc_stat, str(len(dc)), "in a domain · no blockchain"),
        ("Showing", str(len(bc) + len(dc) + len(ob)),
         f"filter: {'blockchain only' if blockchain_only else 'all calls'} · {domain_choice}"),
        ("Last scan", scan_day, scan_hour),
    ]
    if other_blockchain is not None:
        stats.insert(1, ("Other blockchain", str(len(ob)), "open · not qualified"))
    st.markdown(
        '<div class="rif-stats">' + "".join(
            f'<div class="rif-stat"><div class="rif-stat-label">{html.escape(label)}</div>'
            f'<div class="rif-stat-value">{html.escape(value)}</div>'
            f'<div class="rif-stat-sub">{html.escape(sub)}</div></div>'
            for label, value, sub in stats
        ) + "</div>",
        unsafe_allow_html=True,
    )

    if bc:
        if not blockchain_only:
            st.subheader(f"{bc_label} · {len(bc)}")
            st.caption("Qualified: open, research funding, blockchain content, domain match, eligibility."
                       if rich else
                       "Announced with a future opening date; not open yet and no agent findings are attached.")
        for row_start in range(0, len(bc), 2):
            columns = st.columns(2, gap="medium")
            for column, call in zip(columns, bc[row_start:row_start + 2]):
                with column:
                    # A statement, not a conditional expression: Streamlit "magic"
                    # prints a bare expression's value, which showed "None".
                    if rich:
                        render_call_card(call)
                    else:
                        _render_upcoming_card(call)
    elif not ob:
        st.info(empty_status)

    if ob:
        st.subheader(f"Other blockchain calls · {len(ob)} — not qualified")
        st.caption("Open and blockchain-related, but they did not pass the research, eligibility or verification "
                   "gates. Shown as context only: not counted as qualified and carry no agent findings.")
        for row_start in range(0, len(ob), 2):
            columns = st.columns(2, gap="medium")
            for column, call in zip(columns, ob[row_start:row_start + 2]):
                with column:
                    _render_other_blockchain_card(call)

    if dc:
        st.subheader(f"{dc_label} · {len(dc)}")
        st.caption("Match a domain but contain no blockchain content. Shown as context only: not counted as "
                   "qualified calls and carry no agent findings.")
        for row_start in range(0, len(dc), 2):
            columns = st.columns(2, gap="medium")
            for column, call in zip(columns, dc[row_start:row_start + 2]):
                with column:
                    _render_domain_card(call, upcoming=not rich)

    if not bc and not dc:
        st.info("No call matches these filters." if needle or domain_choice != "All domains"
                else "No call found in the latest scan.")

    if others:
        st.write("")
        with st.expander(f"Other open calls ({len(others)}) — did not qualify"):
            groups: dict[str, list[dict[str, Any]]] = {}
            for item in others:
                groups.setdefault(_plain_reason(item.get("reasons") or []), []).append(item)
            for reason, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
                st.markdown(f"**{reason}** · {len(items)}")
                st.markdown("\n".join(
                    f"- [{str(i.get('title') or 'Untitled')}]({i['source_url']})" if i.get("source_url")
                    else f"- {str(i.get('title') or 'Untitled')}"
                    for i in items
                ))
    if rich:
        st.caption("Qualified = open, research funding, blockchain content, in the 7 domains, "
                   "with a stated problem and eligibility.")


def render_pipeline_page() -> None:
    from core.pipeline_progress import load_progress

    st.markdown(_CARD_CSS, unsafe_allow_html=True)
    st.title("Pipeline")
    st.caption("Live view of the current run: which stage is working, which agents have finished, and what "
               "each one kept. Refreshing the page reads the latest written state.")
    runs = latest_pipeline_runs(1)
    if not runs:
        st.info("No scan yet. Run `python run_cycle.py` on the host to start one.")
        return
    run_root = runs[0]
    if load_progress(run_root / "workflow") is None:
        st.info(f"No live progress was recorded for the latest run ({pretty_scan_time(run_root.name)}). "
                "Runs started before progress tracking show their results on **Open calls**.")
        return
    render_pipeline_workflow(run_root)


def render_open_calls() -> None:
    st.markdown(_CARD_CSS, unsafe_allow_html=True)
    st.title("Open calls")
    st.caption("Live funding calls that fit your research domains. Open and upcoming calls are in separate tabs; "
               "the filters apply inside each. Light / dark: ⋮ menu (top right).")
    run_root = calls_run_root()
    if run_root is None:
        st.info("No scan yet. Run `python run_pipeline.py` on the host to scan live funding sources.")
        return
    qualified, others = collect_open_calls(run_root)
    from core.domain_calls import collect_domain_calls, collect_other_blockchain, collect_status_calls

    open_domain = collect_domain_calls(run_root)["calls"]
    other_blockchain = collect_other_blockchain(
        run_root, qualified_urls={str(call.get("source_url") or "") for call in qualified}
    )
    upcoming_blockchain = collect_status_calls(run_root, status="UPCOMING_CALL", blockchain=True)
    upcoming_domain = collect_status_calls(run_root, status="UPCOMING_CALL", blockchain=False)

    open_tab, upcoming_tab = st.tabs([
        f"Open calls ({len(qualified) + len(open_domain)})",
        f"Upcoming calls ({len(upcoming_blockchain) + len(upcoming_domain)})",
    ])
    with open_tab:
        _render_status_view(
            run_root=run_root, prefix="open", blockchain_calls=qualified, domain_calls=open_domain,
            other_blockchain=other_blockchain, others=others, default_blockchain_only=True, rich=True,
            bc_label="Blockchain research calls", dc_label="Domain calls — non-blockchain",
            bc_stat="Blockchain calls", dc_stat="Domain-only calls",
            empty_status="No blockchain call matches these filters.",
        )
    with upcoming_tab:
        _render_status_view(
            run_root=run_root, prefix="upcoming", blockchain_calls=upcoming_blockchain,
            domain_calls=upcoming_domain, other_blockchain=None, others=[],
            default_blockchain_only=False, rich=False,
            bc_label="Upcoming blockchain calls", dc_label="Upcoming domain calls — non-blockchain",
            bc_stat="Upcoming blockchain", dc_stat="Upcoming domain-only",
            empty_status="No blockchain upcoming call in the latest scan.",
        )


# Session keys saved to disk so a browser reload keeps the user's progress.
_PERSIST_KEYS = ("as_candidates", "as_query", "as_pick", "as_inspection", "as_trace",
                 "as_scan", "as_review", "as_done", "as_form_query", "as_form_agents", "as_form_domains", "as_form_focus",
                 "as_last_added", "as_test_results", "as_sync_note")
_PERSIST_PREFIXES = ("as_sel_", "as_agents_", "as_doms_", "as_one_", "as_name_")
_FLOW_KEYS = ("as_candidates", "as_pick", "as_inspection", "as_query", "as_done", "as_trace",
              "as_scan", "as_review", "as_last_added", "as_test_results", "as_confirm_remove", "as_sync_note")
_GITHUB_REPO = re.compile(r"^https://github\.com/[^/]+/[^/#?]+/?$")


def _url_id(url: str) -> str:
    import hashlib

    return hashlib.sha1(url.rstrip("/").lower().encode("utf-8")).hexdigest()[:12]


def _persist_add_source() -> None:
    from core import add_source_state

    state = st.session_state
    values = {k: state[k] for k in _PERSIST_KEYS if k in state}
    values.update({k: state[k] for k in list(state.keys()) if str(k).startswith(_PERSIST_PREFIXES)})
    try:
        add_source_state.save_state(values)
    except Exception as exc:  # never break the page because the state file cannot be written
        st.caption(f"Progress could not be saved ({type(exc).__name__}).")


def _restore_add_source() -> None:
    from core import add_source_state

    state = st.session_state
    if state.get("as_restored"):
        return
    saved = add_source_state.load_state()
    if isinstance(saved.get("as_pick"), dict) and "agents" not in saved["as_pick"]:
        saved = {}  # progress saved by an older version of this page
    for key, value in saved.items():
        if key in _PERSIST_KEYS or key.startswith(_PERSIST_PREFIXES):
            state[key] = value
    state["as_restored"] = True


def _rerun() -> None:
    _persist_add_source()
    st.rerun()


def _reset_add_source() -> None:
    from core import add_source_state

    for key in _FLOW_KEYS:
        st.session_state.pop(key, None)
    for key in [k for k in st.session_state if str(k).startswith(_PERSIST_PREFIXES)]:
        st.session_state.pop(key, None)
    add_source_state.clear_state()


def _evidence_text(fit: Any, limit: int = 5) -> str:
    return ", ".join(fit.evidence[:limit]) or "no evidence"


def _domains_text(detected: list[Any]) -> str:
    return "; ".join(f"{domain} ({', '.join(terms[:3])})" for domain, terms in detected) or "none found"


def _agent_issue(agent: str, url: str, configured: dict[str, list[str]]) -> str:
    from core import user_sources as us

    if any(d.startswith(us.AGENT_LABELS[agent] + ": ") for d in configured.get(us._url_key(url), [])):
        return "already configured for this agent"
    if agent == "opensource" and not _GITHUB_REPO.match(url):
        return "the Open source agent needs a GitHub repository URL"
    return ""


def _inspect_into_state(url: str, agents: list[str], domains: list[str]) -> None:
    from core import user_sources as us

    st.session_state["as_inspection"] = us.inspect_url(url, agents[0] if len(agents) == 1 else None,
                                                       domains=domains or None)
    st.session_state.pop("as_trace", None)


def _sync_sources_to_github(agents: list[str], message: str) -> str:
    """Commit changed source files to GitHub; returns a status sentence for the user."""
    from core import sources_git

    if not sources_git.is_enabled():
        return ("Saved on this machine only. To make added sources permanent in a hosted app, "
                "configure a GitHub token (Streamlit secrets: RIF_GITHUB_TOKEN).")
    result = sources_git.commit_for_agents(agents, message)
    if result.failures:
        details = "; ".join(f"{Path(path).name}: {error}" for path, error in result.failures)
        return f"Saved locally, but the GitHub commit failed ({details}). Commit sources/ manually."
    if result.committed:
        return (f"Committed {len(result.committed)} source file(s) to "
                f"{sources_git.settings()['repo']} ({sources_git.settings()['branch']}), so it is permanent.")
    return "No source-file change to commit (already up to date on GitHub)."


def _add_items(items: list[dict[str, Any]], focus: str) -> None:
    """Add approved (page, agent, domains) items, then report per item."""
    from core import user_sources as us

    state = st.session_state
    results, added = [], []
    for item in items:
        name = (item.get("name") or item.get("title") or urlsplit(item["url"]).hostname or item["url"])[:120]
        try:
            us.add_user_source(item["agent"], name, item["url"], item["domains"], focus)
        except us.UserSourceError as exc:
            results.append(f"Not added to {us.AGENT_LABELS[item['agent']]}: {exc}")
            continue
        except Exception as exc:
            results.append(f"Not added to {us.AGENT_LABELS[item['agent']]}: {type(exc).__name__}: {exc}")
            continue

        added.append({"agent": item["agent"], "url": item["url"], "name": name})
        results.append(f"Added \"{name}\" to the {us.AGENT_LABELS[item['agent']]} agent ({', '.join(item['domains'])})")
        try:
            us.sync_registry_for(item["agent"], item["url"])
        except Exception as exc:
            # The source is already in the agent's file; do not report it as "not added".
            results.append(f"The {us.AGENT_LABELS[item['agent']]} source registry could not be refreshed "
                           f"({type(exc).__name__}: {exc}); it will refresh on the next run.")
    sync_note = _sync_sources_to_github([item["agent"] for item in added], None) if added else ""
    _reset_add_source()
    state["as_done"] = ". ".join(results) + (". Added sources are collected on every run, like the built-in sources."
                                             if added else ". Nothing was added.")
    state["as_sync_note"] = sync_note
    state["as_last_added"] = added
    _rerun()


def _run_site_scan(url: str) -> None:
    from core import add_source_state
    from core.agent_fit import scan_site

    discarded = add_source_state.load_discarded()
    with st.spinner("Reading this page and the pages it links to, for every agent..."):
        given, found, notes = scan_site(url, skip=lambda link: add_source_state.is_discarded(link, discarded))
    # Pages that fit no agent are shown for review, not silently discarded: a scoring
    # miss must not remove a page permanently without the user's approval.
    unfit = [f for f in found if not f.agent]
    if unfit:
        notes.append(f"{len(unfit)} linked page(s) fit no agent; review them below.")
    st.session_state["as_scan"] = {"url": url, "given": given, "found": [f for f in found if f.agent],
                                   "unfit": unfit, "notes": notes}


def _render_site_scan(url: str, pick: dict[str, Any], auto: bool) -> None:
    """Scan a page and its linked pages for every agent; add only what the user approves."""
    from core import add_source_state
    from core import user_sources as us

    state = st.session_state
    st.markdown("#### Pages on this site")
    scan = state.get("as_scan")
    if scan is None or scan["url"] != url:
        if auto:
            _run_site_scan(url)
            scan = state["as_scan"]
        else:
            st.caption("Check this page and the pages it links to for every agent (nothing is added without your approval).")
            if st.button("Scan this site for all agents"):
                _run_site_scan(url)
                _rerun()
            return

    given, notes = scan["given"], scan["notes"]
    if given is None:
        st.warning(" ".join(notes) or "The page could not be read.")
        return
    if given.agent:
        also = [us.AGENT_LABELS[a] for a in given.alternatives]
        st.markdown(f"**The URL you gave** fits **{us.AGENT_LABELS[given.agent]}** (evidence: {', '.join(given.evidence[:4])})"
                    + (f" and also fits: **{', '.join(also)}**." if also else "."))
    else:
        st.markdown("**The URL you gave fits no agent.**")
    discarded = add_source_state.load_discarded()
    useful = [f for f in scan["found"] if not add_source_state.is_discarded(f.url, discarded)]
    if useful:
        st.markdown(f"**Inside it, {len(useful)} page(s) fit an agent.** Tick the ones to add. The agents and research "
                    "domains are the app's suggestions from each page's text; you can change both, or discard a page.")
    else:
        st.info("No linked page fits an agent.")
    agents = list(us.AGENT_FILES)
    configured = us.configured_urls()
    for index, finding in enumerate(useful, start=1):
        uid = _url_id(finding.url)
        page_domains = [d for d, _terms in (finding.domains or [])]
        state.setdefault(f"as_sel_{uid}", False)
        state.setdefault(f"as_agents_{uid}", [finding.agent])
        # The page's own evidence decides its domains; the site-wide choice is only a fallback.
        state.setdefault(f"as_doms_{uid}", list(page_domains) or list(pick["domains"]))
        already = configured.get(us._url_key(finding.url), [])
        with st.container(border=True):
            c1, c2 = st.columns([5, 1.3])
            c1.checkbox(f"Page #{index}: {finding.title or finding.url}", key=f"as_sel_{uid}")
            c1.caption(f"{finding.url}  \nAgent evidence: {', '.join(finding.evidence[:5])}"
                       + (f"  \nAlso fits: {', '.join(us.AGENT_LABELS[a] for a in finding.alternatives)}" if finding.alternatives else "")
                       + f"  \nDomains on the page: {_domains_text(finding.domains or [])}"
                       + (f"  \nAlready configured: {'; '.join(already)}" if already else ""))
            if c2.button("Discard", key=f"as_discard_{uid}", width="stretch"):
                add_source_state.discard([finding.url], "discarded by you")
                for key in (f"as_sel_{uid}", f"as_agents_{uid}", f"as_doms_{uid}", f"as_name_{uid}", "as_review"):
                    state.pop(key, None)
                _rerun()
            d1, d2 = st.columns(2)
            d1.multiselect("Agents", agents, key=f"as_agents_{uid}", format_func=lambda a: us.AGENT_LABELS[a])
            d2.multiselect("Research domains", list(us.DOMAINS), key=f"as_doms_{uid}",
                           placeholder="None detected — pick at least one")
            state.setdefault(f"as_name_{uid}", (finding.title or finding.url)[:120])
            st.text_input("Source name", key=f"as_name_{uid}")
    for note in notes:
        st.caption(note)
    unfit = scan.get("unfit") or []
    if unfit:
        with st.expander(f"Checked and not used — fit no agent ({len(unfit)})"):
            st.caption("These linked pages carried no agent evidence. They are kept here for review and are not "
                       "discarded unless you discard them.")
            for finding in unfit:
                st.markdown(f"- [{finding.title or finding.url}]({finding.url})")
            if st.button("Discard these pages", key="as_discard_unfit"):
                add_source_state.discard([finding.url for finding in unfit], "discarded by you")
                scan["unfit"] = []
                state["as_scan"] = scan
                _rerun()
    hidden = add_source_state.discarded_for_site(url)
    if hidden:
        if st.button(f"Show {len(hidden)} discarded page(s) from this site again"):
            add_source_state.restore_site(url)
            _run_site_scan(url)
            _rerun()

    selected = []
    for finding in useful:
        uid = _url_id(finding.url)
        if not state.get(f"as_sel_{uid}"):
            continue
        for agent in state.get(f"as_agents_{uid}") or []:
            selected.append({"url": finding.url, "title": finding.title, "agent": agent,
                             "name": state.get(f"as_name_{uid}") or finding.title or finding.url,
                             "domains": list(state.get(f"as_doms_{uid}") or [])})
    if st.button(f"Review selected ({len(selected)})", disabled=not selected):
        state["as_review"] = selected
        _rerun()

    review = state.get("as_review")
    if review:
        configured = us.configured_urls()
        st.markdown("#### Please confirm")
        st.markdown("These will be added — nothing has been added yet:")
        ok_items = []
        for item in review:
            issue = _agent_issue(item["agent"], item["url"], configured)
            if not item["domains"]:
                issue = issue or "no research domain chosen"
            st.markdown(f"- **{item.get('name') or item.get('title') or item['url']}** → **{us.AGENT_LABELS[item['agent']]}** · "
                        f"domains: {', '.join(item['domains']) or '—'}  \n  {item['url']}"
                        + (f" — **will be skipped: {issue}**" if issue else ""))
            if not issue:
                ok_items.append(item)
        b1, b2 = st.columns(2)
        if b1.button(f"Confirm and add ({len(ok_items)})", type="primary", width="stretch", disabled=not ok_items):
            _add_items(ok_items, pick["focus"])
        if b2.button("Back", width="stretch"):
            state.pop("as_review", None)
            _rerun()


def render_add_source() -> None:
    from core import user_sources as us

    _restore_add_source()
    try:
        restored = us.ensure_user_sources()
        for row in restored:
            us.sync_registry_for(row["agent"], row["url"])
        if restored:
            st.info(f"Restored {len(restored)} added source(s) that were missing from the source files "
                    "(for example after a git checkout): " + "; ".join(r["url"] for r in restored))
    except Exception as exc:
        st.caption(f"Added sources could not be checked ({type(exc).__name__}).")
    _render_add_source_body()
    _persist_add_source()

    # ---- sources the user added
    rows = us.list_user_sources()
    st.subheader(f"Sources you added ({len(rows)})")
    if not rows:
        st.caption("None yet.")
    for index, row in enumerate(rows):
        c1, c2 = st.columns([6, 1])
        c1.markdown(f"**{row['name']}** · {us.AGENT_LABELS[row['agent']]} · added {row.get('added_at') or '—'}  \n{row['url']}")
        if c2.button("Remove", key=f"as_rm_{index}", width="stretch"):
            st.session_state["as_confirm_remove"] = {"agent": row["agent"], "name": row["name"], "url": row["url"]}
            _rerun()
        pending = st.session_state.get("as_confirm_remove")
        if pending and pending["url"] == row["url"] and pending["agent"] == row["agent"]:
            st.warning(f"Remove \"{row['name']}\" from the {us.AGENT_LABELS[row['agent']]} agent? "
                       "It will no longer be collected and will not be restored.")
            k1, k2 = st.columns(2)
            if k1.button("Yes, remove it", key=f"as_rm_yes_{index}", type="primary", width="stretch"):
                try:
                    us.remove_user_source(row["agent"], row["name"])
                except Exception as exc:
                    st.error(f"Could not remove it: {type(exc).__name__}: {exc}")
                else:
                    try:
                        us.sync_registry_for(row["agent"], row["url"])
                    except Exception as exc:
                        st.warning(f"Removed, but the source registry could not be refreshed "
                                   f"({type(exc).__name__}: {exc}).")
                    st.session_state["as_sync_note"] = _sync_sources_to_github(
                        [row["agent"]], f"Remove source from the RIF app: {row['name']}")
                    st.session_state.pop("as_confirm_remove", None)
                    st.session_state.pop("as_done", None)
                    _rerun()
            if k2.button("Keep it", key=f"as_rm_no_{index}", width="stretch"):
                st.session_state.pop("as_confirm_remove", None)
                _rerun()
    if rows:
        st.caption("Added sources are saved in `sources/`. With GitHub sync on they are committed and the "
                   "lab server picks them up on its next pull.")


def _render_add_source_body() -> None:
    from core import user_sources as us
    from core.agent_fit import best_agents, fits_agent, trace_pages

    st.title("Add a source")
    st.caption("Give a name or a link. Pick agents and research domains, or leave them empty to let the app decide "
               "from the page text. Nothing is added until you confirm. Your progress is kept if the page reloads.")
    state = st.session_state
    if state.get("as_done"):
        st.success(state["as_done"])
    if state.get("as_sync_note"):
        st.info(state["as_sync_note"])
    last = state.get("as_last_added") or []
    if last:
        if st.button(f"Test collection now ({len(last)} source{'s' if len(last) != 1 else ''})",
                     help="Runs each agent's own collection code on the new source, exactly as a pipeline run does."):
            results = []
            for item in last:
                with st.spinner(f"Collecting {item['url']} with the {us.AGENT_LABELS[item['agent']]} agent..."):
                    results.append({**item, "result": us.test_collect(item["agent"], item["url"])})
            state["as_test_results"] = results
            _rerun()
    for item in state.get("as_test_results") or []:
        r = item["result"]
        label = f"{us.AGENT_LABELS[item['agent']]} agent · {item['url']}"
        if not r.get("ok"):
            st.error(f"{label}: collection failed — {r.get('error')}")
            continue
        summary = (f"{label}: fetched {r['pages']} page(s), produced {r['documents']} document(s)"
                   + (f", status {r['status']}" if r.get("status") else "") + f" in {r['seconds']} s.")
        (st.success if r["documents"] else st.warning)(summary + ("" if r["documents"] else
            " No document passed the agent's relevance filters for the current research context."))
        if r.get("titles"):
            st.caption("Documents: " + "; ".join(t for t in r["titles"] if t))
        for message in (r.get("warnings") or []) + (r.get("errors") or []):
            st.caption(f"Note: {message}")

    # ---- step 1: what and where
    with st.container(border=True):
        query = st.text_input("Name or URL", placeholder="e.g. Gitcoin   or   https://gitcoin.co/grants", key="as_form_query")
        c1, c2 = st.columns(2)
        agents = c1.multiselect("Add to agents", list(us.AGENT_FILES), key="as_form_agents",
                                format_func=lambda a: us.AGENT_LABELS[a], placeholder="Let the app decide")
        domains = c2.multiselect("Research domains", list(us.DOMAINS), key="as_form_domains",
                                 placeholder="Let the app decide")
        focus = st.text_input("Note (optional)", placeholder="What should the agent look for on this site?", key="as_form_focus")
        b1, b2 = st.columns([1, 4])
        if b1.button("Find website", type="primary", disabled=not query.strip()):
            _reset_add_source()
            state["as_query"] = query.strip()
            if us.looks_like_url(query):
                state["as_candidates"] = [{"label": query.strip(), "description": "the link you gave",
                                           "url": us.normalize_url(query)}]
            else:
                with st.spinner("Looking up the official website..."):
                    try:
                        state["as_candidates"] = us.find_url_candidates(query)
                    except Exception as exc:
                        state["as_candidates"] = []
                        st.error(f"Lookup failed ({type(exc).__name__}). Paste the link instead.")
        if state.get("as_candidates") is not None and b2.button("Start over"):
            _reset_add_source()
            _rerun()

    candidates = state.get("as_candidates")
    if candidates is None:
        return
    # ---- step 2: is this the right URL?
    if not candidates:
        st.warning(f"No official website found for \"{state.get('as_query')}\". Paste the link instead.")
        return
    if not state.get("as_inspection"):
        st.subheader("Is this the right website?")
        pick = st.radio("Website", list(range(len(candidates))), label_visibility="collapsed",
                        format_func=lambda i: f"{candidates[i]['label']} — {candidates[i]['url']}"
                        + (f"  ({candidates[i]['description']})" if candidates[i].get("description") else ""))
        if candidates[0].get("wikidata"):
            st.caption("Found via Wikidata's \"official website\" field. That is usually the homepage; "
                       "the next step checks the page and the pages it links to.")
        b1, b2 = st.columns(2)
        if b1.button("Yes, this one", type="primary", width="stretch"):
            state["as_pick"] = {"agents": list(agents), "domains": list(domains), "focus": focus,
                                "by_name": bool(candidates[pick].get("wikidata")),
                                "name": candidates[pick]["label"] if candidates[pick].get("wikidata") else ""}
            with st.spinner("Checking the page, which agents and research domains it suits..."):
                _inspect_into_state(candidates[pick]["url"], list(agents), list(domains))
            _rerun()
        if b2.button("No, cancel", width="stretch"):
            _reset_add_source()
            _rerun()
        return

    # ---- step 3: page check, site scan, this page
    inspection = state["as_inspection"]
    pick = state["as_pick"]
    url = inspection.final_url or inspection.url
    fits = inspection.agent_fits
    suggested = [f for f in fits if fits_agent(fits, f.agent)][:3]
    detected = inspection.detected_domains or []
    st.subheader("Check before adding")
    with st.container(border=True):
        st.markdown(f"**Page title:** {inspection.title or '—'}")
        st.markdown(f"**URL:** {url}")
        if inspection.final_url and inspection.final_url.rstrip('/') != inspection.url.rstrip('/'):
            st.caption(f"Redirected from {inspection.url}")
        st.markdown(f"**Research domains detected on the page:** {_domains_text(detected)}")
        robots = {True: "allowed", False: "not allowed"}.get(inspection.robots_allowed, "unknown")
        st.markdown(f"**robots.txt:** {robots} · **HTTP status:** {inspection.status or '—'}")

    chosen = list(pick["agents"])
    not_fit = [a for a in chosen if not (fits and fits_agent(fits, a))]
    _render_site_scan(url, pick, auto=not chosen or bool(pick.get("by_name")) or bool(not_fit) or not fits)

    # ---- this page only
    st.markdown("#### Or add just this page")
    uid = _url_id(url)
    configured = us.configured_urls()
    fit_by_agent = {f.agent: f for f in fits}
    options: list[tuple[str, str, bool]] = []  # (agent, label, default ticked)
    for agent in chosen:
        own = fit_by_agent.get(agent)
        if fits and fits_agent(fits, agent):
            options.append((agent, f"{us.AGENT_LABELS[agent]} — fits this page (evidence: {_evidence_text(own)})", True))
        else:
            reason = f"evidence: {_evidence_text(own)}" if own and own.evidence else "no evidence on this page"
            options.append((agent, f"{us.AGENT_LABELS[agent]} — does not look like a good fit ({reason})", False))
    for fit in suggested:
        if fit.agent not in chosen:
            options.append((fit.agent, f"{us.AGENT_LABELS[fit.agent]} — suggested by the app (evidence: {_evidence_text(fit)})", False))

    if chosen and not_fit:
        others = [us.AGENT_LABELS[f.agent] for f in suggested if f.agent not in chosen]
        chosen_fit = [us.AGENT_LABELS[a] for a in chosen if a not in not_fit]
        names = ", ".join(us.AGENT_LABELS[a] for a in not_fit)
        verdict = []
        if chosen_fit:
            verdict.append(f"Of the agents you picked, it fits: {', '.join(chosen_fit)}.")
        if others:
            verdict.append(f"It also fits: {', '.join(others)}." if chosen_fit else f"It fits: {', '.join(others)}.")
        if not suggested:
            verdict.append("No agent is a good fit for this URL itself; see the pages on this site above.")
        elif not others:
            verdict.append("No other agent is a good fit for this URL itself.")
        st.warning(f"This page does not look like a good fit for: {names}. " + " ".join(verdict))
        if len(chosen) == 1 and st.button(f"Find a better page for {us.AGENT_LABELS[chosen[0]]} on this site"):
            with st.spinner("Following the site's links and checking each page..."):
                state["as_trace"] = {"agent": chosen[0], "pages": trace_pages(url, chosen[0])}
            _rerun()
    if not options:
        if fits and best_agents(fits):
            st.warning("This page itself fits no agent clearly (see the pages on this site above). "
                       "To add it anyway, pick agents below.")
        else:
            st.warning("The page has too little readable text to tell which agent it suits "
                       "(often a JavaScript-only page). Pick agents below, or paste a more specific page.")

    trace = state.get("as_trace")
    if trace and chosen and trace["agent"] == chosen[0]:
        given = next((p for p in trace["pages"] if p.note == "the page you gave"), None)
        given_score = given.score if given else 0.0
        better = [p for p in trace["pages"] if p.note != "the page you gave" and p.score >= 8 and p.score > given_score]
        checked = len(trace["pages"]) - (1 if given else 0)
        if better:
            st.markdown(f"**Pages on this site that fit the {us.AGENT_LABELS[trace['agent']]} agent better** "
                        f"(checked {checked} linked pages):")
            choice = st.radio("Better pages", list(range(len(better))), label_visibility="collapsed",
                              format_func=lambda i: f"{better[i].title or better[i].url} — {better[i].url} "
                              f"(evidence: {', '.join(better[i].evidence[:4])})")
            if st.button("Use this page", type="primary"):
                with st.spinner("Checking the page..."):
                    _inspect_into_state(better[choice].url, chosen, pick["domains"])
                _rerun()
        else:
            st.info(f"No linked page on this site fits the {us.AGENT_LABELS[trace['agent']]} agent better "
                    f"(checked {checked} linked pages). You can still add this page, or paste a specific page.")

    ticked: list[str] = []
    if options:
        st.caption("Tick the agents to add this page to:")
        for agent, label, default in options:
            key = f"as_one_{uid}_{agent}"
            issue = _agent_issue(agent, url, configured)
            state.setdefault(key, default and not issue)
            st.checkbox(label + (f" — cannot add: {issue}" if issue else ""), key=key, disabled=bool(issue))
            if state.get(key) and not issue:
                ticked.append(agent)
    else:
        manual_key = f"as_one_{uid}_manual"
        state.setdefault(manual_key, [])
        manual = st.multiselect("Agents", list(us.AGENT_FILES), key=manual_key, format_func=lambda a: us.AGENT_LABELS[a])
        for agent in manual:
            issue = _agent_issue(agent, url, configured)
            if issue:
                st.error(f"{us.AGENT_LABELS[agent]}: {issue}")
            else:
                ticked.append(agent)

    dom_key = f"as_one_{uid}_domains"
    state.setdefault(dom_key, list(pick["domains"]) or [d for d, _terms in detected])
    if not pick["domains"]:
        st.caption(f"Research domains suggested from the page text: {_domains_text(detected)}. You can change them.")
    page_domains = st.multiselect("Research domains for this page", list(us.DOMAINS), key=dom_key,
                                  placeholder="None detected — pick at least one")
    for problem in inspection.problems:
        if "Already configured" not in problem:
            st.error(problem)
    for warning in inspection.warnings:
        st.warning(warning)
    name_key = f"as_one_{uid}_name"
    state.setdefault(name_key, pick["name"] or inspection.title or "")
    name = st.text_input("Source name", key=name_key)
    blocking = [p for p in inspection.problems if "Already configured" not in p]
    if not page_domains:
        st.info("Pick at least one research domain: none was found on the page text.")
    b1, b2 = st.columns(2)
    if b1.button(f"Add this page to {len(ticked)} agent(s)", type="primary", width="stretch",
                 disabled=not ticked or bool(blocking) or not name.strip() or not page_domains):
        _add_items([{"url": url, "title": inspection.title, "name": name.strip(), "agent": agent,
                     "domains": list(page_domains)} for agent in ticked], pick["focus"])
    if b2.button("No, cancel", key="as_cancel2", width="stretch"):
        _reset_add_source()
        _rerun()


def render_sources() -> None:
    """List, edit and delete every agent's URLs (curated and user-added)."""
    import pandas as pd

    from core import user_sources as us

    st.title("Sources")
    st.caption("The URLs each agent reads. Changes apply from the next pipeline run. "
               "To add a URL, use **Add source** (it checks the page and suggests the right agent).")
    from core import sources_git

    config = sources_git.commit_config()
    if config["enabled"]:
        st.caption(f"Changes here and in **Add source** are committed to "
                   f"**{config['repo']}** ({config['branch']}), so they survive a redeploy.")
    else:
        st.warning("GitHub sync is off: source changes stay on this machine only and are lost when a "
                   "hosted app redeploys. Set `RIF_GITHUB_TOKEN` in the app's secrets to keep them.")
    agents = list(us.AGENT_FILES)
    agent = st.selectbox("Agent", agents, format_func=lambda a: us.AGENT_LABELS.get(a, a))
    rows = us.list_agent_sources(agent)
    st.dataframe(
        pd.DataFrame([{"Name": r["name"], "URL": r["url"], "Focus": r["focus"][:120],
                       "Added by you": "yes" if r["user_added"] else ""} for r in rows]),
        hide_index=True, width="stretch",
        column_config={"URL": st.column_config.LinkColumn("URL")},
    )
    if not rows:
        st.info("This agent has no sources.")
        return
    names = [r["name"] for r in rows]
    name = st.selectbox("Source to change", names, key=f"src_pick_{agent}")
    row = next(r for r in rows if r["name"] == name)
    edit_tab, delete_tab = st.tabs(["Edit", "Delete"])

    with edit_tab:
        new_url = st.text_input("URL", value=row["url"], key=f"src_url_{agent}_{name}")
        new_focus = st.text_area("Focus (what this agent should look for on the page)", value=row["focus"],
                                 key=f"src_focus_{agent}_{name}", height=80)
        check_key = f"src_check_{agent}_{name}"
        if st.button("Check URL", key=f"src_checkbtn_{agent}_{name}"):
            with st.spinner("Checking the page (HTTP, robots.txt, duplicates)…"):
                result = us.inspect_url(us.normalize_url(new_url), agent, crawler_check=False)
            st.session_state[check_key] = {"url": us.normalize_url(new_url), "problems": list(result.problems),
                                           "warnings": list(result.warnings), "status": result.status,
                                           "title": result.title,
                                           "duplicates": [d for d in result.duplicate_of
                                                          if d != f"{us.AGENT_LABELS[agent]}: {name}"]}
        check = st.session_state.get(check_key)
        unchanged_url = us._url_key(new_url) == us._url_key(row["url"])
        if check and check["url"] == us.normalize_url(new_url):
            # The URL being edited always matches itself; ignore that duplicate.
            problems = [p for p in check["problems"] if not (unchanged_url and "already" in p.lower())]
            if problems:
                st.error("Cannot save: " + "; ".join(problems))
            else:
                st.success(f"Page reachable (HTTP {check['status']}): {check['title'] or check['url']}")
            for warning in check["warnings"]:
                st.warning(warning)
            if check["duplicates"] and not unchanged_url:
                st.warning("Also used by: " + ", ".join(check["duplicates"]))
            if not problems and st.button("Save changes", type="primary", key=f"src_save_{agent}_{name}"):
                try:
                    us.edit_source(agent, name, new_url, new_focus)
                except us.UserSourceError as exc:
                    st.error(str(exc))
                else:
                    st.session_state.pop(check_key, None)
                    st.success("Saved. The change applies from the next pipeline run.")
                    st.info(_sync_sources_to_github([agent], f"Edit source from the RIF app: {name}"))
                    _rerun()
        elif not unchanged_url or new_focus.strip() != row["focus"]:
            st.info("Click **Check URL** before saving.")

    with delete_tab:
        st.write(f"Delete **{name}** (`{row['url']}`) from the {us.AGENT_LABELS[agent]} agent?")
        if not row["user_added"]:
            st.warning("This is one of the project's curated sources. Deleting it removes it from "
                       f"`sources/{us.AGENT_FILES[agent][0]}` (tracked in git).")
        confirm = st.checkbox("Yes, delete this source", key=f"src_confirm_{agent}_{name}")
        if st.button("Delete", type="primary", disabled=not confirm, key=f"src_delete_{agent}_{name}"):
            try:
                us.delete_source(agent, name)
            except us.UserSourceError as exc:
                st.error(str(exc))
            else:
                st.success(f"Deleted {name}.")
                st.info(_sync_sources_to_github([agent], f"Delete source from the RIF app: {name}"))
                _rerun()


def main() -> None:
    st.set_page_config(page_title="RIF", page_icon="🔎", layout="wide")
    st.sidebar.title("RIF")
    st.sidebar.caption("Research Intelligence Framework")
    pages = ["Open calls", "Pipeline", "Sources", "Add source"]
    # Keep the current page in the URL (?page=...) so a browser reload returns to it.
    current = st.query_params.get("page", pages[0])
    page = st.sidebar.radio("Page", pages, index=pages.index(current) if current in pages else 0,
                            label_visibility="collapsed")
    if st.query_params.get("page") != page:
        st.query_params["page"] = page
    if page == "Open calls":
        render_open_calls()
    elif page == "Pipeline":
        render_pipeline_page()
    elif page == "Sources":
        render_sources()
    elif page == "Add source":
        render_add_source()


if __name__ == "__main__":
    main()
