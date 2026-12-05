"""Live pipeline progress for the Streamlit workflow diagram.

``run_pipeline.py`` writes ``workflow/pipeline_progress.json`` as it moves through
the real stages, so the UI can show which node is running without talking to the
pipeline process. Writes are atomic, thread-safe (collectors run in a thread
pool) and throttled; a progress failure must never break the pipeline.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.file_lock import atomic_write_json

PROGRESS_FILENAME = "pipeline_progress.json"

STAGES: tuple[tuple[str, str], ...] = (
    ("funding", "Funding"),
    ("call_gate", "Call gate"),
    ("collection", "Collector agents"),
    ("relevance_gate", "Relevance gate"),
    ("synthesis", "Synthesis"),
    ("ideas", "Ideas"),
    ("proposals", "Proposals"),
)

AGENTS: tuple[tuple[str, str], ...] = (
    ("literature", "Literature"),
    ("lab", "Labs"),
    ("company", "Company"),
    ("regulation", "Regulation"),
    ("opensource", "Open source"),
    ("practitioner", "Practitioner"),
    ("investment", "Investment"),
    ("failure", "Failure"),
    ("data_availability", "Data availability"),
    ("hackathon", "Hackathon"),
    ("expert", "Expert"),
)

TERMINAL = {"done", "failed", "skipped"}


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def _elapsed_seconds(started: str | None, ended: str | None) -> float | None:
    if not started or not ended:
        return None
    try:
        start = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(ended).replace("Z", "+00:00"))
    except ValueError:
        return None
    return max((end - start).total_seconds(), 0.0)


class ProgressWriter:
    """Write one run's live stage/agent state.

    Parameters
    ----------
    run_id:
        Pipeline run identifier.
    workflow_dir:
        Directory that receives ``pipeline_progress.json``.
    min_interval:
        Minimum seconds between ordinary updates (stage transitions and terminal
        agent states are written immediately).
    snapshot_dir:
        Optional tracked snapshot directory (for the hosted UI). When it exists,
        every write is mirrored there; the deploy script creates it once.
    """

    def __init__(
        self,
        run_id: str,
        workflow_dir: Path,
        *,
        min_interval: float = 5.0,
        snapshot_dir: Path | None = None,
        heartbeat_interval: float = 60.0,
    ) -> None:
        self.run_id = str(run_id)
        self.workflow_dir = Path(workflow_dir)
        self.path = self.workflow_dir / PROGRESS_FILENAME
        self.snapshot_dir = Path(snapshot_dir) if snapshot_dir else None
        self.min_interval = max(float(min_interval), 0.0)
        self._lock = threading.RLock()
        self._last_write = 0.0
        self._dirty = False
        self._stop = threading.Event()
        self._heartbeat: threading.Thread | None = None
        started = _iso_now()
        self._data: dict[str, Any] = {
            "run_id": self.run_id,
            "status": "running",
            "started_at": started,
            "updated_at": started,
            "ended_at": None,
            "stopped_at": None,
            "detail": "",
            "stages": [
                {
                    "id": stage_id,
                    "label": label,
                    "status": "pending",
                    "started_at": None,
                    "ended_at": None,
                    "detail": "",
                }
                for stage_id, label in STAGES
            ],
            "agents": [
                {
                    "name": name,
                    "label": label,
                    "status": "pending",
                    "sources_done": 0,
                    "sources_total": 0,
                    "kept": 0,
                    "reason": "",
                }
                for name, label in AGENTS
            ],
        }
        resumed = self._load_existing()
        if resumed is not None:
            # One document per cycle: a later stage must not erase the stages
            # that already finished earlier in the same run.
            self._data = resumed
            self._data["status"] = "running"
            self._data["ended_at"] = None
            self._data["stopped_at"] = None
        self._write(force=True)
        if heartbeat_interval and heartbeat_interval > 0:
            self._heartbeat = threading.Thread(
                target=self._heartbeat_loop,
                args=(float(heartbeat_interval),),
                name="rif-progress-heartbeat",
                daemon=True,
            )
            self._heartbeat.start()

    def _heartbeat_loop(self, interval: float) -> None:
        """Keep updated_at fresh during one long stage (e.g. the funding crawl)."""
        while not self._stop.wait(interval):
            with self._lock:
                if self._data["status"] != "running":
                    return
                self._write(force=True)

    def _load_existing(self) -> dict[str, Any] | None:
        """Return the existing document when it belongs to this same run."""
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        if str(payload.get("run_id")) != self.run_id:
            return None
        if not isinstance(payload.get("stages"), list) or not isinstance(payload.get("agents"), list):
            return None
        return payload

    # ------------------------------------------------------------------ state
    def _stage(self, stage_id: str) -> dict[str, Any]:
        for stage in self._data["stages"]:
            if stage["id"] == stage_id:
                return stage
        raise KeyError(f"Unknown pipeline stage: {stage_id}")

    def _agent(self, agent_name: str) -> dict[str, Any] | None:
        for agent in self._data["agents"]:
            if agent["name"] == agent_name:
                return agent
        return None

    def stage(self, stage_id: str, status: str, *, detail: str | None = None) -> None:
        with self._lock:
            stage = self._stage(stage_id)
            stage["status"] = status
            if status == "running" and not stage["started_at"]:
                stage["started_at"] = _iso_now()
            if status in TERMINAL:
                stage["ended_at"] = _iso_now()
                if not stage["started_at"]:
                    stage["started_at"] = stage["ended_at"]
            if detail is not None:
                stage["detail"] = str(detail)
            self._write(force=True)

    def detail(self, stage_id: str, detail: str) -> None:
        with self._lock:
            self._stage(stage_id)["detail"] = str(detail)
            self._write(force=False)

    def skipped_after(self, stage_id: str) -> None:
        """Mark every stage after ``stage_id`` as skipped (flow stopped early)."""
        with self._lock:
            started = False
            for stage in self._data["stages"]:
                if started and stage["status"] == "pending":
                    stage["status"] = "skipped"
                    stage["ended_at"] = _iso_now()
                if stage["id"] == stage_id:
                    started = True
            self._write(force=True)

    def set_agent_total(self, agent_name: str, total: int) -> None:
        with self._lock:
            agent = self._agent(agent_name)
            if agent is not None:
                agent["sources_total"] = max(int(total), 0)
            self._write(force=False)

    def set_agent_kept(self, agent_name: str, kept: int) -> None:
        """Record evidence kept for an agent without changing its run status."""
        with self._lock:
            agent = self._agent(agent_name)
            if agent is not None:
                agent["kept"] = max(int(kept), 0)
            self._write(force=False)

    def agent(
        self,
        agent_name: str,
        status: str,
        *,
        sources_done: int | None = None,
        sources_total: int | None = None,
        kept: int | None = None,
        reason: str | None = None,
    ) -> None:
        with self._lock:
            agent = self._agent(agent_name)
            if agent is None:
                return
            terminal = status in TERMINAL or bool(reason)
            agent["status"] = status
            if sources_done is not None:
                agent["sources_done"] = max(int(sources_done), 0)
            if sources_total is not None:
                agent["sources_total"] = max(int(sources_total), agent["sources_done"])
            if kept is not None:
                agent["kept"] = max(int(kept), 0)
            if reason is not None:
                agent["reason"] = str(reason)
            self._write(force=terminal)

    def stopped(self, stage_id: str, detail: str) -> None:
        with self._lock:
            self._data["stopped_at"] = stage_id
            self._data["detail"] = str(detail)
            self._write(force=True)

    def finish(self, status: str = "completed", *, detail: str | None = None) -> None:
        with self._lock:
            self._data["status"] = status
            self._data["ended_at"] = _iso_now()
            if detail is not None:
                self._data["detail"] = str(detail)
            for stage in self._data["stages"]:
                if stage["status"] == "running":
                    stage["status"] = "done" if status == "completed" else "failed"
                    stage["ended_at"] = _iso_now()
            self._write(force=True)
            self._stop.set()

    # ------------------------------------------------------------------- disk
    def _write(self, *, force: bool) -> None:
        now = time.monotonic()
        if not force and self._last_write and now - self._last_write < self.min_interval:
            self._dirty = True
            return
        self._data["updated_at"] = _iso_now()
        try:
            atomic_write_json(self.path, self._data)
            if self.snapshot_dir is not None and self.snapshot_dir.exists():
                atomic_write_json(self.snapshot_dir / PROGRESS_FILENAME, self._data)
        except Exception:
            # Progress is observability only; never break a live run for it.
            pass
        self._last_write = now
        self._dirty = False

    def flush(self) -> None:
        with self._lock:
            self._write(force=True)


def load_progress(workflow_dir: Path) -> dict[str, Any] | None:
    """Read a progress document defensively; missing or corrupt means no status."""
    import json

    path = Path(workflow_dir) / PROGRESS_FILENAME
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("stages"), list):
        return None
    return payload


def stage_elapsed(stage: dict[str, Any]) -> float | None:
    return _elapsed_seconds(stage.get("started_at"), stage.get("ended_at"))
