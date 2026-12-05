"""A week-long pipeline cycle made of resumable stages.

One cycle covers seven days and runs as several invocations, not one process:

    day 1-2  funding      discover calls and write the validated contexts
    day 3-6  collect      the 11 collector agents, continuing across days
    day 7    downstream   relevance gate, synthesis, ideas, proposals
    day 7    report       close the cycle and write its summary

Each invocation reads the cycle state, does the next slice of work that is still
pending, and records what it finished. A stage that already completed is skipped,
so a restart never repeats finished work and a crashed run resumes where it
stopped. Old cycles are kept; ``prunable`` only reports a cycle whose calls are all
closed, and deletion is opt-in.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from core.file_lock import atomic_write_json

CYCLE_FILENAME = "cycle_state.json"
CYCLE_DAYS = 7
# A short pause after a cycle completes, so back-to-back cycles do not hammer the
# machine without a break. Override with RIF_CYCLE_COOLDOWN_MINUTES.
CYCLE_COOLDOWN_MINUTES = 3.0
# A collector that fails transiently is retried on later slices; after this many
# attempts it is treated as given up so a permanently broken source cannot loop.
MAX_AGENT_ATTEMPTS = 3


def _cooldown_minutes() -> float:
    raw = os.environ.get("RIF_CYCLE_COOLDOWN_MINUTES", str(CYCLE_COOLDOWN_MINUTES))
    try:
        return max(float(raw), 0.0)
    except ValueError:
        return CYCLE_COOLDOWN_MINUTES


STAGES: tuple[tuple[str, str], ...] = (
    ("funding", "Funding"),
    ("collect", "Collector agents"),
    ("downstream", "Relevance gate and proposals"),
    ("report", "Cycle report"),
)

# Which days of the cycle each stage is meant to occupy (1-based, inclusive).
STAGE_DAYS: dict[str, tuple[int, int]] = {
    "funding": (1, 2),
    "collect": (3, 6),
    "downstream": (7, 7),
    "report": (7, 7),
}

STAGE_ORDER = [stage for stage, _ in STAGES]
TERMINAL_CALL_STATUSES = {
    "completed", "completed_no_proposal", "failed_quality_gate",
    "failed_proposal_generation", "no_research_opportunity",
    "no_usable_evidence", "no_relevant_evidence",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    return value.isoformat()


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@dataclass
class Cycle:
    cycle_id: str
    root: Path
    data: dict[str, Any]

    # ------------------------------------------------------------------ fields
    @property
    def started_at(self) -> datetime | None:
        return _parse(self.data.get("started_at"))

    @property
    def ends_at(self) -> datetime | None:
        return _parse(self.data.get("ends_at"))

    @property
    def day(self) -> int:
        """1-based day of the cycle, clamped to the cycle length."""
        started = self.started_at
        if started is None:
            return 1
        elapsed = (_now() - started).days
        return max(1, min(elapsed + 1, CYCLE_DAYS))

    @property
    def expired(self) -> bool:
        ends = self.ends_at
        return bool(ends and _now() >= ends)

    def stage(self, name: str) -> dict[str, Any]:
        stages = self.data.setdefault("stages", {})
        return stages.setdefault(name, {"status": "pending", "started_at": None,
                                        "ended_at": None, "detail": "", "attempts": 0})

    def stage_status(self, name: str) -> str:
        return str(self.stage(name).get("status") or "pending")

    def next_stage(self) -> str | None:
        for name in STAGE_ORDER:
            if self.stage_status(name) not in {"done", "skipped"}:
                return name
        return None

    def mark(self, name: str, status: str, detail: str = "") -> None:
        stage = self.stage(name)
        stage["status"] = status
        stage["attempts"] = int(stage.get("attempts") or 0) + (1 if status == "running" else 0)
        if status == "running" and not stage.get("started_at"):
            stage["started_at"] = _iso(_now())
        if status in {"done", "failed", "skipped"}:
            stage["ended_at"] = _iso(_now())
        if detail:
            stage["detail"] = detail
        self.save()

    # ------------------------------------------------------------- agent work
    def agent_status(self, agents: list[str]) -> dict[str, str]:
        recorded = self.data.setdefault("agents", {})
        status: dict[str, str] = {}
        for name in agents:
            entry = recorded.get(name)
            # mark_agent stores a record; tolerate a bare status string from
            # hand-edited state files.
            if isinstance(entry, dict):
                status[name] = str(entry.get("status") or "pending")
            elif entry:
                status[name] = str(entry)
            else:
                status[name] = "pending"
        return status

    def pending_agents(self, agents: list[str], max_attempts: int = MAX_AGENT_ATTEMPTS) -> list[str]:
        """Agents still worth running in this cycle.

        A failed agent is retried on the next slice — a transient network error
        must not silently drop a collector for the rest of the week — but only up
        to ``max_attempts`` times, so one permanently broken source cannot retry
        forever.
        """
        recorded = self.agent_status(agents)
        return [
            name for name in agents
            if recorded[name] not in {"done"} and not self.agent_given_up(name, max_attempts)
        ]

    def mark_agent(self, name: str, status: str, detail: str = "") -> None:
        entry = self.data.setdefault("agents", {}).setdefault(name, {})
        entry["status"] = status
        entry["attempts"] = int(entry.get("attempts") or 0) + 1
        if status in {"done", "failed"}:
            entry["ended_at"] = _iso(_now())
        if detail:
            entry["detail"] = detail
        self.save()

    def agent_attempts(self, name: str) -> int:
        entry = (self.data.get("agents") or {}).get(name)
        return int((entry or {}).get("attempts") or 0) if isinstance(entry, dict) else 0

    def agent_given_up(self, name: str, max_attempts: int = MAX_AGENT_ATTEMPTS) -> bool:
        entry = (self.data.get("agents") or {}).get(name) or {}
        return (isinstance(entry, dict)
                and str(entry.get("status")) == "failed"
                and self.agent_attempts(name) >= max_attempts)

    # ------------------------------------------------------------------ calls
    def call_status(self, call_id: str) -> str:
        record = (self.data.setdefault("calls", {}) or {}).get(call_id) or {}
        return str(record.get("status") or "pending")

    def mark_call(self, call_id: str, status: str, detail: str = "") -> None:
        record = self.data.setdefault("calls", {}).setdefault(call_id, {})
        record["status"] = status
        record["updated_at"] = _iso(_now())
        if detail:
            record["detail"] = detail
        self.save()

    def pending_calls(self, call_ids: list[str]) -> list[str]:
        return [call_id for call_id in call_ids if self.call_status(call_id) not in TERMINAL_CALL_STATUSES]

    # ------------------------------------------------------------------ files
    def save(self) -> None:
        self.data["updated_at"] = _iso(_now())
        self.data["day"] = self.day
        atomic_write_json(self.root / "workflow" / CYCLE_FILENAME, self.data)
        # A copy at the cycle root so the UI can read cycle metadata directly.
        atomic_write_json(self.root / CYCLE_FILENAME, self.data)

    def complete(self, detail: str = "") -> None:
        self.data["status"] = "completed"
        self.data["completed_at"] = _iso(_now())
        if detail:
            self.data["detail"] = detail
        self.save()


# --------------------------------------------------------------------- store
def runs_root(output_root: Path | str = "outputs/pipeline_run") -> Path:
    return Path(output_root)


def cycle_path(cycle_id: str, output_root: Path | str = "outputs/pipeline_run") -> Path:
    return runs_root(output_root) / f"cycle-{cycle_id}"


def create_cycle(output_root: Path | str = "outputs/pipeline_run",
                 started_at: datetime | None = None,
                 days: int = CYCLE_DAYS) -> Cycle:
    """Create a new cycle directory.

    Resuming an open cycle is ``open_cycle``'s job; this always creates a new one,
    with a numeric suffix when the date-based id is already taken, so a completed
    or expired cycle is never handed back as if it were current.
    """
    start = started_at or _now()
    cycle_id = start.strftime("%Y%m%d")
    root = cycle_path(cycle_id, output_root)
    suffix = 1
    while (root / "workflow" / CYCLE_FILENAME).exists() or (root / CYCLE_FILENAME).exists():
        cycle_id = f"{start.strftime('%Y%m%d')}-{suffix}"
        root = cycle_path(cycle_id, output_root)
        suffix += 1
    root.mkdir(parents=True, exist_ok=True)
    data = {
        "cycle_id": cycle_id,
        "status": "running",
        "started_at": _iso(start),
        "ends_at": _iso(start + timedelta(days=days)),
        "cycle_days": days,
        "created_at": _iso(_now()),
        "updated_at": _iso(_now()),
        "day": 1,
        "stages": {},
        "agents": {},
        "calls": {},
    }
    cycle = Cycle(cycle_id, root, data)
    cycle.save()
    return cycle


def load_cycle(cycle_id: str, output_root: Path | str = "outputs/pipeline_run") -> Cycle | None:
    import json

    root = cycle_path(cycle_id, output_root)
    path = root / "workflow" / CYCLE_FILENAME
    if not path.exists():
        path = root / CYCLE_FILENAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("cycle_id"):
        return None
    return Cycle(str(data["cycle_id"]), root, data)


def open_cycle(output_root: Path | str = "outputs/pipeline_run") -> Cycle:
    """The running cycle, or a new one.

    A cycle is reused only while it is running *and* its window has not ended.
    A *completed* cycle is returned only for the short cool-down after it
    finished (``RIF_CYCLE_COOLDOWN_MINUTES``, default 3); once that has passed the
    next invocation starts a fresh cycle, so work resumes on its own instead of
    waiting out the window.

    An unfinished cycle whose window *has* ended is marked ``abandoned`` (kept on
    disk, never deleted) before a new one starts, so its state does not claim to
    still be running.
    """
    cycles = list_cycles(output_root)
    for cycle in cycles:
        if cycle.data.get("status") == "running" and cycle.expired:
            cycle.data["status"] = "abandoned"
            cycle.data["abandoned_at"] = _iso(_now())
            cycle.data["detail"] = (
                "the seven-day window ended before every stage finished; "
                "kept for inspection, not deleted"
            )
            cycle.save()
            continue
        if cycle.data.get("status") == "running":
            return cycle
    if cycles:
        newest = cycles[0]
        if newest.data.get("status") == "completed":
            finished = _parse(newest.data.get("completed_at") or newest.data.get("updated_at"))
            cooldown = _cooldown_minutes()
            if finished is not None and cooldown > 0 and _now() - finished < timedelta(minutes=cooldown):
                # Short breather between cycles; the runner reports cycle_complete.
                return newest
    return create_cycle(output_root)


def list_cycles(output_root: Path | str = "outputs/pipeline_run") -> list[Cycle]:
    root = runs_root(output_root)
    if not root.is_dir():
        return []
    cycles: list[Cycle] = []
    for entry in sorted(root.iterdir(), reverse=True):
        if not entry.is_dir() or not entry.name.startswith("cycle-"):
            continue
        cycle = load_cycle(entry.name.removeprefix("cycle-"), output_root)
        if cycle is not None:
            cycles.append(cycle)
    cycles.sort(key=lambda c: str(c.data.get("started_at") or ""), reverse=True)
    return cycles


def prune_report(output_root: Path | str = "outputs/pipeline_run") -> dict[str, Any]:
    """Which cycles may be deleted: only those whose calls have all closed.

    Nothing is deleted here. ``delete_cycle`` performs the deletion the caller
    explicitly asks for.
    """
    keep, prunable = [], []
    for cycle in list_cycles(output_root):
        calls = cycle.data.get("calls") or {}
        closed = [call_id for call_id, record in calls.items()
                  if str((record or {}).get("call_closed")) == "True" or (record or {}).get("call_closed") is True]
        finished = cycle.data.get("status") == "completed"
        entry = {"cycle_id": cycle.cycle_id, "status": cycle.data.get("status"),
                 "calls": len(calls), "closed_calls": len(closed)}
        if finished and calls and len(closed) == len(calls):
            prunable.append(entry)
        else:
            keep.append(entry)
    return {"keep": keep, "prunable": prunable}


def delete_cycle(cycle_id: str, output_root: Path | str = "outputs/pipeline_run") -> None:
    """Delete one cycle directory. Callers must have checked ``prune_report``."""
    root = cycle_path(cycle_id, output_root)
    if root.is_dir():
        shutil.rmtree(root)


def cycle_summary(cycle: Cycle) -> dict[str, Any]:
    """The report written when the seven days finish."""
    stages = {name: cycle.stage_status(name) for name in STAGE_ORDER}
    calls = cycle.data.get("calls") or {}
    agents = cycle.data.get("agents") or {}
    return {
        "cycle_id": cycle.cycle_id,
        "status": cycle.data.get("status"),
        "started_at": cycle.data.get("started_at"),
        "ends_at": cycle.data.get("ends_at"),
        "completed_at": cycle.data.get("completed_at"),
        "day_at_report": cycle.day,
        "stages": stages,
        "stages_done": sum(1 for status in stages.values() if status in {"done", "skipped"}),
        "agents": {name: str((record or {}).get("status") or "pending") for name, record in agents.items()},
        "agents_done": sum(1 for record in agents.values() if str((record or {}).get("status")) == "done"),
        "calls": {call_id: str((record or {}).get("status") or "pending") for call_id, record in calls.items()},
        "calls_completed": sum(1 for record in calls.values()
                               if str((record or {}).get("status")) in {"completed", "completed_no_proposal"}),
    }
