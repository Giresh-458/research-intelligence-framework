"""Per-source checkpoints so an interrupted agent resumes instead of restarting.

An agent run is long: it walks dozens of sources, and a network error, a timeout
or a killed process used to lose every source already finished. This module
records the documents produced for each source as soon as that source completes,
keyed by run + agent + source URL.

Resuming returns the recorded documents for sources already finished, so the
agent skips straight past them; unfinished sources are collected normally.

The crawl layer keeps its own persistent page cache (`outputs/crawl_cache.db`),
so a resumed source that was half-read does not refetch what it already has.

Scope: a checkpoint belongs to one run and agent. It is ignored (and left on
disk) once it is older than ``max_age_days``, so a stale file from a much older
run cannot resurrect old evidence — the source is simply collected again.
"""
from __future__ import annotations

import contextvars
import dataclasses
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

from core.file_lock import atomic_write_json

CHECKPOINT_DIR = Path("outputs") / "workflow" / "source_checkpoints"
DEFAULT_MAX_AGE_DAYS = 7
# A source whose documents exceed this are not checkpointed: re-collecting one
# large source is cheaper than carrying its full text in every resume. Measured
# worst case for a normal source is about 50 KB (20 pages x 2500 chars).
MAX_RECORD_BYTES = 2 * 1024 * 1024

# The run id of the agent currently executing. Set by the batch runner so agents do
# not need a new function parameter just to name their checkpoint.
current_agent_run_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_agent_run_id", default=None
)

T = TypeVar("T")


def current_run_id(fallback: str | None = None) -> str | None:
    """The active run id, or ``fallback`` when called outside a batch run."""
    return current_agent_run_id.get() or fallback


def _base_dir() -> Path:
    override = os.environ.get("RIF_CHECKPOINT_DIR", "").strip()
    return Path(override) if override else CHECKPOINT_DIR


def _safe(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-._" else "-" for ch in str(value))
    return cleaned.strip("-.")[:80] or "unknown"


def checkpoint_path(run_id: str, agent: str) -> Path:
    return _base_dir() / _safe(run_id) / f"{_safe(agent)}.json"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _read(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _age_days(payload: dict[str, Any]) -> float | None:
    started = payload.get("started_at")
    if not started:
        return None
    try:
        stamp = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return (datetime.now(UTC) - stamp).total_seconds() / 86400.0


def is_expired(run_id: str, agent: str, max_age_days: float = DEFAULT_MAX_AGE_DAYS) -> bool:
    payload = _read(checkpoint_path(run_id, agent))
    if not payload:
        return False
    age = _age_days(payload)
    return age is not None and age > max_age_days


def _fresh(payload: dict[str, Any], max_age_days: float) -> bool:
    if not payload:
        return False
    age = _age_days(payload)
    return age is None or age <= max_age_days


def completed_sources(run_id: str, agent: str, max_age_days: float = DEFAULT_MAX_AGE_DAYS) -> dict[str, list[dict]]:
    """source_url -> recorded documents, for this run/agent, if not stale."""
    payload = _read(checkpoint_path(run_id, agent))
    if not _fresh(payload, max_age_days):
        return {}
    sources = payload.get("sources")
    if not isinstance(sources, dict):
        return {}
    return {
        str(url): list(record.get("documents") or [])
        for url, record in sources.items()
        if isinstance(record, dict) and record.get("status") == "done"
    }


def resume(run_id: str, agent: str, source_url: str,
           document_cls: type[T] | None = None,
           max_age_days: float = DEFAULT_MAX_AGE_DAYS) -> list[Any] | None:
    """Recorded documents for a finished source, or None when it must be collected.

    ``document_cls`` rebuilds the agent's own document type from the stored fields;
    a record that no longer matches the class (the dataclass changed) is treated as
    unfinished, so the source is collected again rather than loaded wrongly.
    """
    records = completed_sources(run_id, agent, max_age_days)
    stored = records.get(source_url)
    if stored is None:
        return None
    if document_cls is None:
        return list(stored)
    restored: list[Any] = []
    valid_fields = {field.name for field in dataclasses.fields(document_cls)}
    for item in stored:
        if not isinstance(item, dict):
            return None
        if set(item) - valid_fields:
            return None
        try:
            restored.append(document_cls(**item))
        except TypeError:
            return None
    return restored


def record(run_id: str, agent: str, source_url: str, documents: list[Any],
           detail: str = "", max_age_days: float = DEFAULT_MAX_AGE_DAYS) -> None:
    """Persist one finished source. Never raises: a checkpoint must not break a run."""
    try:
        path = checkpoint_path(run_id, agent)
        payload = _read(path)
        if not _fresh(payload, max_age_days):
            payload = {"run_id": run_id, "agent": agent, "started_at": _now(), "sources": {}}
        payload.setdefault("sources", {})
        serialized = []
        for document in documents:
            if dataclasses.is_dataclass(document) and not isinstance(document, type):
                serialized.append(dataclasses.asdict(document))
            elif isinstance(document, dict):
                serialized.append(document)
            else:
                return  # unknown type: do not record a partial result
        if len(json.dumps(serialized, ensure_ascii=False)) > MAX_RECORD_BYTES:
            # Too large to checkpoint; the source is simply collected again next
            # time rather than bloating every resume.
            return
        payload["sources"][source_url] = {
            "status": "done",
            "documents": serialized,
            "count": len(serialized),
            "detail": detail,
            "finished_at": _now(),
        }
        payload["updated_at"] = _now()
        atomic_write_json(path, payload)
    except Exception:  # observability/resume support only
        return


def mark_failed(run_id: str, agent: str, source_url: str, reason: str) -> None:
    """Note a source that errored, so the next attempt retries it (not skipped)."""
    try:
        path = checkpoint_path(run_id, agent)
        payload = _read(path)
        payload.setdefault("started_at", _now())
        payload.setdefault("sources", {})
        payload["sources"][source_url] = {
            "status": "failed", "documents": [], "count": 0,
            "detail": str(reason)[:300], "finished_at": _now(),
        }
        payload["updated_at"] = _now()
        atomic_write_json(path, payload)
    except Exception:
        return


def summary(run_id: str, agent: str) -> dict[str, Any]:
    payload = _read(checkpoint_path(run_id, agent))
    sources = payload.get("sources") or {}
    done = [url for url, record in sources.items() if (record or {}).get("status") == "done"]
    failed = [url for url, record in sources.items() if (record or {}).get("status") == "failed"]
    return {"agent": agent, "run_id": run_id, "done": len(done), "failed": len(failed),
            "started_at": payload.get("started_at"), "expired": is_expired(run_id, agent)}


def clear(run_id: str, agent: str | None = None) -> int:
    """Delete checkpoints for a run (all agents when ``agent`` is None)."""
    base = _base_dir() / _safe(run_id)
    removed = 0
    if agent:
        path = base / f"{_safe(agent)}.json"
        if path.exists():
            path.unlink()
            removed += 1
        return removed
    if base.is_dir():
        for path in base.glob("*.json"):
            path.unlink()
            removed += 1
    return removed
