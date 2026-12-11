"""Run one slice of a week-long cycle.

Every stage writes into the *cycle* directory and stamps the *same* run id, so
evidence collected on day 3 and day 5 belongs to one run and normalization does
not reject the earlier day's records.

Each call of this module performs the next pending piece of work and returns; the
caller (a systemd timer) invokes it again later. Completed stages and finished
agents are skipped, so a restart continues instead of starting over.
"""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from core.agent_registry import DOWNSTREAM_FUNDING_CONTEXT_AGENTS
from core.batch2 import audit_collector_artifacts, evaluate_collection_health, is_safe_path_component, minimum_healthy_collectors, prepare_batch2_source_registry
from core.batch_runner import execute_batch_run
from core.cycle import STAGE_ORDER, Cycle, open_cycle
from core.file_lock import atomic_write_json
from core.funding_selection import FundingCallContext
from core.normalization import save_normalized_collection_records
from core.schemas import ALLOWED_RESEARCH_AREAS, normalize_area

from run_pipeline import (
    _apply_agent_kept,
    _apply_collection_task_results,
    _collector_progress_callback,
    _collector_source_totals,
    _research_context_quality_reasons,
    audit_optional_adaptive_research_artifacts,
    build__selected_call_context,
    get_all_open_funding_calls,
    run_stage,
    select_collection_areas,
)
from core.batch2 import validate_batch1_context, validate_evidence_ledger, validate_normalized_handoff
from core.mission_gate import relevance as mission_relevance

FUNDING_RELATIVE = Path("intermediate") / "funding"
CONTEXTS_RELATIVE = Path("workflow") / "funding_contexts.json"


def force_refresh_each_cycle() -> bool:
    """``RIF_CYCLE_FORCE_REFRESH=1``: every cycle refetches every source.

    Sources carry a weekly or monthly ``fetch_frequency``, and a cycle only shows
    the evidence it fetched itself. That fits a cycle that lasts a week; the cloud
    runner instead completes one cycle per day, so without this the cycles after
    the first would skip most sources and show almost no findings.
    """
    return os.environ.get("RIF_CYCLE_FORCE_REFRESH", "").strip().lower() in {"1", "true", "yes", "on"}


def cycle_run_id(cycle: Cycle) -> str:
    """One run id for the whole cycle: evidence from every day shares it."""
    return f"cycle-{cycle.cycle_id}"


# --------------------------------------------------------------------- funding
def run_funding(cycle: Cycle, *, sources_path: str = "sources/funding_sources.yaml",
                max_open_calls: int | None = None, area: str | None = None,
                scheduled_refresh: bool = True) -> dict[str, Any]:
    """Days 1-2: discover calls and publish the validated contexts."""
    run_id = cycle_run_id(cycle)
    root = cycle.root
    (root / "workflow").mkdir(parents=True, exist_ok=True)

    progress = None
    try:
        from core.pipeline_progress import ProgressWriter

        progress = ProgressWriter(run_id, root / "workflow",
                                  snapshot_dir=None, heartbeat_interval=15)
        progress.stage("funding", "running", detail="scanning configured sources")
    except Exception:
        progress = None

    def finish_funding(status: str, detail: str) -> None:
        if progress is None:
            return
        progress.stage("funding", status, detail=detail)
        progress.finish("completed" if status == "done" else "failed", detail=detail)

    funding_payload = {
        "sources_path": sources_path,
        "posts_per_source": 6,
        "analysis_mode": "collect_only",
        "output_dir": str(root / FUNDING_RELATIVE),
        "run_id": run_id,
        # A cycle crawls for days: do not force a full refetch on every day, or
        # day 2 would repeat day 1's work instead of continuing it (unless every
        # cycle is meant to start fresh, see force_refresh_each_cycle).
        "force_refresh": (not scheduled_refresh) or force_refresh_each_cycle(),
        "require_domain_mappings": True,
    }
    cycle.mark("funding", "running", "scanning configured sources")
    funding_result = run_stage("funding", "configured_scan", area, funding_payload)
    if not funding_result.get("outputs"):
        cycle.mark("funding", "failed", "no funding opportunities discovered")
        finish_funding("failed", "no funding opportunities discovered")
        return {"status": "no_funding_candidates"}

    valid_calls, rejected = get_all_open_funding_calls(funding_result, require_domain_match=True)
    if not valid_calls:
        detail = f"no valid open call ({len(rejected)} rejected)"
        cycle.mark("funding", "failed", detail)
        finish_funding("failed", detail)
        return {"status": "no_open_call", "rejected": len(rejected)}

    calls: list[dict[str, Any]] = []
    contexts: list[FundingCallContext] = []
    rejected_non_research: list[dict[str, Any]] = []
    rejected_unverified: list[dict[str, Any]] = []
    for call in valid_calls:
        context = build__selected_call_context(call)
        intent = getattr(context.research_context, "research_intent", None) if context.research_context else None
        if intent != "research":
            rejected_non_research.append({"call": call, "reason": "non_research" if intent == "non_research" else "unrecognized_intent"})
            continue
        issues = _research_context_quality_reasons(context.research_context)
        issues.extend(validate_batch1_context(context))
        if list(dict.fromkeys(issues)):
            rejected_unverified.append({"call": call, "reason": "research_context_unverified", "reasons": issues})
            continue
        calls.append(call)
        contexts.append(context)

    if max_open_calls:
        calls, contexts = calls[:max_open_calls], contexts[:max_open_calls]
    if not contexts:
        detail = "open calls found, none with verified research intent"
        cycle.mark("funding", "failed", detail)
        finish_funding("failed", detail)
        return {"status": "no_research_opportunity"}

    atomic_write_json(root / CONTEXTS_RELATIVE, {
        "run_id": run_id,
        "batch1_run_id": run_id,
        "cycle_id": cycle.cycle_id,
        "context_validation": {
            "status": "VALIDATED",
            "scope": "selected_contexts_only",
            "batch1_run_id": run_id,
            "validated_funding_call_ids": sorted(str(context.funding_call_id) for context in contexts),
        },
        "funding_contexts": [context.to_dict() for context in contexts],
    })
    for call, context in zip(calls, contexts):
        cycle.data.setdefault("calls", {})[context.funding_call_id] = {
            "title": call.get("title") or call.get("program_name"),
            "deadline": call.get("deadline"),
            "status": "pending",
            "call_closed": _is_closed(call),
        }
    atomic_write_json(root / "workflow" / "funding_selection.json", {
        "run_id": run_id,
        "selected": calls,
        "rejected_calls": rejected,
        "rejected_non_research": rejected_non_research,
        "rejected_unverified_research_context": rejected_unverified,
    })
    detail = f"{len(contexts)} valid call(s)"
    cycle.mark("funding", "done", detail)
    finish_funding("done", detail)
    return {"status": "ok", "calls": len(contexts)}


def _is_closed(call: dict[str, Any]) -> bool:
    deadline = str(call.get("deadline") or "")[:10]
    if not deadline:
        return False
    try:
        return datetime.fromisoformat(deadline).date() < datetime.now(UTC).date()
    except ValueError:
        return False


def load_contexts(cycle: Cycle) -> list[FundingCallContext]:
    try:
        payload = json.loads((cycle.root / CONTEXTS_RELATIVE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [FundingCallContext.from_dict(item) for item in payload.get("funding_contexts") or []]


# --------------------------------------------------------------------- collect
def run_collect(cycle: Cycle, agent_names: list[str] | None = None) -> dict[str, Any]:
    """Days 3-6: run the collector agents that have not finished yet."""
    contexts = load_contexts(cycle)
    if not contexts:
        cycle.mark("collect", "skipped", "no funding context to collect for")
        return {"status": "no_contexts"}
    agents = sorted(agent_names or DOWNSTREAM_FUNDING_CONTEXT_AGENTS)
    pending = cycle.pending_agents(agents)
    if not pending:
        cycle.mark("collect", "done", "all collectors already finished")
        return {"status": "already_done", "agents": 0}

    run_id = cycle_run_id(cycle)
    root = cycle.root
    (root / "workflow").mkdir(parents=True, exist_ok=True)
    cycle.mark("collect", "running", f"{len(pending)} of {len(agents)} agents pending")
    try:
        prepare_batch2_source_registry(root / "workflow", force=False)
    except Exception as exc:
        cycle.mark("collect", "failed", f"source registry preparation failed: {exc}")
        return {"status": "registry_failed", "error": str(exc)}

    progress = None
    try:
        from core.pipeline_progress import ProgressWriter

        progress = ProgressWriter(run_id, root / "workflow",
                                  snapshot_dir=None, heartbeat_interval=15)
        # Collect only runs after the funding scan and the call gate succeeded.
        progress.stage("funding", "done")
        progress.stage("call_gate", "done")
        progress.stage("collection", "running", detail=f"{len(pending)} agent(s) pending")
        for name, total in _collector_source_totals(pending).items():
            progress.set_agent_total(name, total)
    except Exception:
        progress = None

    callback = _collector_progress_callback(progress, len(pending)) if progress else None
    try:
        plan = execute_batch_run(
            agent_names=pending,
            area_names=[None],
            mode="configured_scan",
            base_input_data={
                "analysis_mode": "collect_only",
                "run_id": run_id,
                "pipeline_run_dir": str(root),
                "force_refresh": force_refresh_each_cycle(),
                "allow_llm_refinement": False,
                "allow_llm_analysis": False,
            },
            execution_mode="parallel",
            max_workers=6,
            timeout_budget_seconds=4 * 3600,
            dry_run=False,
            # One report per slice: a day-wide name was overwritten by the next
            # slice, so the cross-slice health gate only ever saw the last batch.
            report_path=root / "workflow" / f"collect_report_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json",
            funding_contexts=contexts,
            progress_callback=callback,
        )
    except Exception as exc:
        cycle.mark("collect", "failed", f"collection failed: {exc}")
        return {"status": "failed", "error": str(exc)}

    tasks = plan.get("tasks", []) if isinstance(plan, dict) else []
    try:
        # Collection spans several slices. Agents that finished in an earlier
        # slice still own their intermediate directories; passing only this
        # slice's pending agents made the audit quarantine that evidence as
        # "unexpected", leaving downstream with nothing to analyse.
        already_finished = set(agents) - set(pending)
        tasks, audit = audit_collector_artifacts(
            root, tasks, expected_agents=set(pending), run_id=run_id,
            allowed_extra_agents={"funding"} | already_finished,
        )
    except Exception as exc:
        cycle.mark("collect", "failed", f"artifact audit failed: {exc}")
        return {"status": "audit_failed", "error": str(exc)}

    finished = 0
    for task in tasks:
        if not isinstance(task, dict):
            continue
        name = str(task.get("agent_name") or "")
        status = str(task.get("status") or "")
        ok = status in {"success", "partial_success", "partial_limit"}
        if not name:
            continue
        if ok:
            cycle.mark_agent(name, "done", status)
            finished += 1
        else:
            first_error = next((str(e) for e in (task.get("errors") or [])[:1]), status)
            cycle.mark_agent(name, "failed", first_error)
    remaining = cycle.pending_agents(agents)
    if progress is not None:
        _apply_collection_task_results(progress, tasks)
        if remaining:
            # This stage continues on a later slice. Closing the document would
            # grey out a cycle that is still running.
            progress.detail("collection", f"{finished} of {len(agents)} agents finished; continuing")
            progress.flush()
        else:
            progress.finish("completed", detail=f"{finished} agent(s) finished")
    given_up = [name for name in agents if cycle.agent_given_up(name)]
    atomic_write_json(root / "workflow" / "collect_last_slice.json", {
        "run_id": run_id,
        "agents_run": pending,
        "agents_finished": finished,
        "agents_remaining": remaining,
        "agents_given_up": given_up,
        "artifact_audit_status": (audit or {}).get("status"),
    })
    if remaining:
        cycle.mark("collect", "pending", f"{len(remaining)} agent(s) still pending; continuing on the next day")
        return {"status": "partial", "finished": finished, "remaining": remaining}

    # The single-run pipeline refuses to go downstream unless enough collectors
    # produced evidence. The cycle must apply the same gate, or it would generate
    # proposals from one agent's thin evidence. All collector artifacts from every
    # slice are in this run directory, so re-auditing them covers the whole stage.
    from core.batch2 import evaluate_collection_health, minimum_healthy_collectors

    all_tasks: list[dict[str, Any]] = []
    for report_path in sorted((root / "workflow").glob("collect_report_*.json")):
        try:
            payload = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        all_tasks.extend(task for task in (payload.get("tasks") or []) if isinstance(task, dict))
    min_required = minimum_healthy_collectors(len(agents))
    healthy, healthy_count = evaluate_collection_health(all_tasks, min_required, set(agents))
    if not healthy:
        detail = f"only {healthy_count} of {len(agents)} collectors produced evidence (need {min_required})"
        cycle.mark("collect", "failed", detail)
        if progress is not None:
            progress.stage("collection", "failed", detail=detail)
        atomic_write_json(root / "workflow" / "collect_health.json",
                          {"run_id": run_id, "healthy": healthy_count, "required": min_required,
                           "status": "blocked_collection_health"})
        return {"status": "unhealthy", "healthy": healthy_count, "required": min_required}

    detail = f"{len(agents)} agent(s) finished ({healthy_count} produced evidence)"
    if given_up:
        # Ended, but not silently: the cycle stops retrying these and says so.
        detail += f"; gave up on {len(given_up)} after repeated failures: {', '.join(given_up)}"
    cycle.mark("collect", "done", detail)
    if progress is not None:
        progress.stage("collection", "done", detail=detail)
    return {"status": "done", "finished": finished, "remaining": [], "given_up": given_up,
            "healthy": healthy_count, "required": min_required}


# ------------------------------------------------------------------ downstream
def run_downstream(cycle: Cycle, *, max_calls_per_slice: int = 2) -> dict[str, Any]:
    """Day 7: relevance gate, synthesis, ideas and proposals, resuming per call."""
    contexts = load_contexts(cycle)
    if not contexts:
        cycle.mark("downstream", "skipped", "no funding context")
        return {"status": "no_contexts"}
    run_id = cycle_run_id(cycle)
    root = cycle.root
    call_ids = [str(context.funding_call_id) for context in contexts]
    pending = cycle.pending_calls(call_ids)
    if not pending:
        cycle.mark("downstream", "done", "every call already processed")
        return {"status": "already_done"}

    cycle.mark("downstream", "running", f"{len(pending)} call(s) pending")
    try:
        from core.pipeline_progress import ProgressWriter

        progress = ProgressWriter(run_id, root / "workflow",
                                  snapshot_dir=None, heartbeat_interval=15)
        progress.stage("funding", "done")
        progress.stage("call_gate", "done")
        progress.stage("collection", "done")
        progress.stage("relevance_gate", "running", detail=f"{len(pending)} call(s) pending")
    except Exception:
        progress = None
    processed: list[str] = []
    for context in contexts:
        if str(context.funding_call_id) not in pending:
            continue
        if len(processed) >= max_calls_per_slice:
            break
        result = _process_one_call(cycle, context, run_id)
        cycle.mark_call(str(context.funding_call_id), result.get("status", "failed"), result.get("detail", ""))
        processed.append(str(context.funding_call_id))

    remaining = cycle.pending_calls(call_ids)
    if progress is not None:
        # The Pipeline page shows "kept N" per agent from the progress file; total
        # what each agent kept across every call processed so far (this slice and
        # earlier ones).
        for agent_name, kept in _kept_counts_for_calls(root, call_ids).items():
            progress.set_agent_kept(agent_name, kept)
        _mark_downstream_stages(progress, len(call_ids), len(remaining))
    if remaining:
        cycle.mark("downstream", "pending", f"{len(remaining)} call(s) still pending")
        return {"status": "partial", "processed": processed, "remaining": remaining}
    cycle.mark("downstream", "done", f"{len(processed)} call(s) processed")
    return {"status": "done", "processed": processed}


def _mark_downstream_stages(progress: Any, total: int, remaining: int) -> None:
    """Close or keep open the per-call stages, replacing the "pending" message."""
    status = "running" if remaining else "done"
    detail = f"{remaining} call(s) pending" if remaining else f"{total} call(s) processed"
    progress.stage("relevance_gate", status, detail=detail)
    for stage_id in ("synthesis", "ideas", "proposals"):
        progress.stage(stage_id, status)


def _process_one_call(cycle: Cycle, context: FundingCallContext, run_id: str) -> dict[str, Any]:
    from core.batch3 import run_batch3_for_call
    from core.agent_registry import COLLECTION_AGENTS

    root = cycle.root
    call_root = root / "calls" / str(context.funding_call_id)
    if not is_safe_path_component(str(context.funding_call_id)):
        return {"status": "failed", "detail": "unsafe call id for a directory name"}
    call_root.mkdir(parents=True, exist_ok=True)

    selection = json.loads((root / "workflow" / "funding_selection.json").read_text(encoding="utf-8"))
    selected = next((item for item in selection.get("selected") or []
                     if str(item.get("call_id") or "") == str(context.funding_call_id)), {})
    atomic_write_json(call_root / "workflow" / "selected_funding_call.json",
                      {"run_id": run_id, "selected": selected})

    expected_agents = set(DOWNSTREAM_FUNDING_CONTEXT_AGENTS)
    accepted_ids: set[Any] = set()
    rejected_ids: set[Any] = set()
    gate_details: list[dict[str, Any]] = []

    def apply_gate(record: dict[str, Any]) -> bool:
        gate = mission_relevance(record, context)
        record["mission_relevance"] = gate
        evidence_id = record.get("evidence_id")
        if gate["passed"]:
            accepted_ids.add(evidence_id)
            return True
        if evidence_id not in rejected_ids:
            rejected_ids.add(evidence_id)
            gate_details.append({
                "record_id": record.get("record_id"), "agent_name": record.get("agent_name"),
                "title": record.get("title"), "source_url": record.get("source_url"), **gate,
            })
        return False

    input_roots = [root / "intermediate" / agent for agent in sorted(expected_agents)]
    input_roots.append(call_root / "intermediate" / "adaptive_research")
    try:
        normalized = save_normalized_collection_records(
            input_roots, call_root, context.funding_call_id, filter_func=apply_gate, target_run_id=run_id,
        )
    except Exception as exc:
        return {"status": "failed", "detail": f"normalization failed: {exc}"}

    records_path = call_root / "normalized" / "records.json"
    try:
        records = json.loads(records_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": "failed", "detail": f"normalized records unreadable: {exc}"}
    if not isinstance(records, list):
        return {"status": "failed", "detail": "normalized records are not a list"}

    _apply_agent_kept_records(call_root, records)
    atomic_write_json(call_root / "workflow" / "mission_relevance_gate.json", {
        "run_id": run_id,
        "input_records": len(accepted_ids) + len(rejected_ids),
        "accepted_records": len(accepted_ids),
        "rejected_records": len(rejected_ids),
        "normalized_records": len(records),
        "details": gate_details,
    })
    if not records:
        return {"status": "no_relevant_evidence", "detail": "nothing passed the relevance gate"}

    areas = {normalize_area(record.get("research_area")) for record in records}
    area = next(iter(areas)) if len(areas) == 1 and next(iter(areas)) in ALLOWED_RESEARCH_AREAS else None
    try:
        run_batch3_for_call(call_root, context, run_stage)
    except Exception as exc:
        return {"status": "failed", "detail": f"processing failed: {exc}"}

    synthesis = run_stage("synthesis", "configured_scan", area, {
        "outputs_root": str(call_root), "output_dir": str(call_root / "synthesis" / "generated"),
        "manifest_dir": str(call_root / "synthesis" / "manifest"),
    }, context)
    synthesis_count = int(synthesis.get("outputs_count", len(synthesis.get("outputs") or [])) or 0)
    if str(synthesis.get("status", "")).lower() not in ("success", "partial_success") or synthesis_count == 0:
        return {"status": "failed_quality_gate", "detail": "synthesis produced no output"}

    idea = run_stage("idea", "configured_scan", area, {
        "output_dir": str(call_root / "ideas"), "manifest_dir": str(call_root / "synthesis" / "manifest"),
        "external_novelty_validation": True,
    }, context)
    if str(idea.get("status", "")).lower() not in ("success", "partial_success"):
        return {"status": "failed", "detail": "idea generation failed"}

    run_stage("proposal", "configured_scan", area, {
        "output_dir": str(call_root / "proposals"), "idea_dir": str(call_root / "ideas"),
        "__selected_call_context": context,
    }, context)
    proposals = sorted(
        path for path in (call_root / "proposals").rglob("*.md")
        if path.name not in {"FINAL_PROPOSAL.md", "insights.md"}
    ) if (call_root / "proposals").exists() else []
    status = "completed" if proposals else "completed_no_proposal"
    atomic_write_json(call_root / "workflow" / "pipeline_report.json", {
        "run_id": run_id, "status": status, "cycle_id": cycle.cycle_id,
        "proposal_count": len(proposals), "normalized_records": len(records),
    })
    return {"status": status, "detail": f"{len(proposals)} proposal(s)"}


def _apply_agent_kept_records(call_root: Path, records: list[dict[str, Any]]) -> None:
    from collections import Counter

    counts = Counter(str(record.get("agent_name") or "") for record in records if isinstance(record, dict))
    atomic_write_json(call_root / "workflow" / "agent_kept.json", dict(counts))


def _kept_counts_for_calls(root: Path, call_ids: list[str]) -> dict[str, int]:
    """Sum each call's ``agent_kept.json`` into one count per agent."""
    from collections import Counter

    totals: Counter[str] = Counter()
    for call_id in call_ids:
        path = root / "calls" / str(call_id) / "workflow" / "agent_kept.json"
        try:
            counts = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(counts, dict):
            continue
        for agent_name, kept in counts.items():
            try:
                totals[str(agent_name)] += max(int(kept), 0)
            except (TypeError, ValueError):
                continue
    totals.pop("", None)
    return dict(totals)


# ----------------------------------------------------------------------- report
def run_report(cycle: Cycle) -> dict[str, Any]:
    """Day 7: close the cycle and write its report. Nothing is deleted."""
    from core.cycle import cycle_summary, prune_report

    try:
        from core.pipeline_progress import ProgressWriter

        progress = ProgressWriter(cycle_run_id(cycle), cycle.root / "workflow",
                                  snapshot_dir=None, heartbeat_interval=15)
        for stage_id in ("funding", "call_gate", "collection", "relevance_gate",
                         "synthesis", "ideas", "proposals"):
            progress.stage(stage_id, "done")
        progress.finish("completed", detail="cycle report written")
    except Exception:
        pass
    cycle.mark("report", "running", "writing the cycle report")
    # Finish the stage before summarising, or the report would count itself as
    # still outstanding (and, before this fix, leave it running forever).
    cycle.mark("report", "done", "cycle report written")
    summary = cycle_summary(cycle)
    summary["pruning"] = prune_report(cycle.root.parent)
    cycle.complete(f"{summary['stages_done']}/{len(STAGE_ORDER)} stages, "
                   f"{summary['calls_completed']} call(s) completed")
    # Record the completion in the report itself: it used to be written before
    # cycle.complete(), so cycle_report.json always showed completed_at: null.
    summary["status"] = cycle.data.get("status")
    summary["completed_at"] = cycle.data.get("completed_at")
    atomic_write_json(cycle.root / "workflow" / "cycle_report.json", summary)
    return summary


# ------------------------------------------------------------------------ next
def run_next(output_root: Path | str = "outputs/pipeline_run", *, stages: list[str] | None = None,
             collectors_per_slice: int | None = None) -> dict[str, Any]:
    """Advance the open cycle by one stage-slice."""
    cycle = open_cycle(output_root)
    wanted = stages or ["funding", "collect", "downstream", "report"]
    if cycle.data.get("status") == "completed":
        return {"status": "cycle_complete", "cycle_id": cycle.cycle_id}
    stage = cycle.next_stage()
    if stage is None:
        return {"status": "cycle_complete", "cycle_id": cycle.cycle_id}
    if stage not in wanted:
        return {"status": "stage_not_requested", "cycle_id": cycle.cycle_id, "stage": stage}

    if stage == "funding":
        result = run_funding(cycle)
    elif stage == "collect":
        agents = None
        if collectors_per_slice:
            pending = cycle.pending_agents(sorted(DOWNSTREAM_FUNDING_CONTEXT_AGENTS))
            agents = pending[:collectors_per_slice]
        result = run_collect(cycle, agents)
    elif stage == "downstream":
        result = run_downstream(cycle)
    else:
        result = run_report(cycle)
    # The slice's own outcome, its stage result, and the cycle's state after it:
    # a caller (systemd, the CLI) needs all three to decide what to do next.
    return {
        "status": "ok",
        "cycle_id": cycle.cycle_id,
        "day": cycle.day,
        "stage": stage,
        "stage_result": result,
        "cycle_status": cycle.data.get("status"),
        "next_stage": cycle.next_stage(),
    }
