"""Advance the week-long RIF cycle by one slice.

    python run_cycle.py                 # do the next pending stage-slice
    python run_cycle.py --status        # show every cycle and its stages
    python run_cycle.py --stage collect --collectors 4
    python run_cycle.py --prune         # list cycles that may be deleted

Each invocation is short (one stage-slice), so a systemd timer can call it several
times a day and the whole cycle still spans seven days.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _print(payload: dict) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


def main() -> int:
    parser = argparse.ArgumentParser(description="Advance the week-long RIF funding cycle.")
    parser.add_argument("--output-root", default="outputs/pipeline_run")
    parser.add_argument("--stage", choices=["funding", "collect", "downstream", "report"],
                        default=None, help="Only run this stage if it is the next pending one.")
    parser.add_argument("--collectors", type=int, default=None,
                        help="Run at most this many still-pending collectors in this slice.")
    parser.add_argument("--max-open-calls", type=int, default=None)
    parser.add_argument("--area", default=None)
    parser.add_argument("--funding-sources", default="sources/funding_sources.yaml")
    parser.add_argument("--scheduled-refresh", action="store_true", default=True,
                        help="Use source refresh schedules (default for a multi-day cycle).")
    parser.add_argument("--force-refresh", action="store_true",
                        help="Refetch every source on this slice; normally wrong for a cycle.")
    parser.add_argument("--status", action="store_true", help="Show cycles and exit.")
    parser.add_argument("--prune", action="store_true", help="List cycles whose calls have all closed.")
    args = parser.parse_args()

    from core.cycle import cycle_summary, list_cycles, prune_report
    from core.cycle_runner import run_funding, run_next

    if args.status:
        _print({"cycles": [
            {"cycle_id": cycle.cycle_id, "day": cycle.day, "status": cycle.data.get("status"),
             "expired": cycle.expired, "stages": cycle_summary(cycle)["stages"]}
            for cycle in list_cycles(args.output_root)
        ]})
        return 0

    if args.prune:
        _print(prune_report(args.output_root))
        return 0

    if args.stage == "funding":
        from core.cycle import open_cycle

        cycle = open_cycle(args.output_root)
        if cycle.stage_status("funding") in {"done", "skipped"}:
            _print({"status": "already_done", "cycle_id": cycle.cycle_id, "stage": "funding"})
            return 0
        result = run_funding(cycle, sources_path=args.funding_sources,
                             max_open_calls=args.max_open_calls, area=args.area,
                             scheduled_refresh=not args.force_refresh)
        _print({"status": "ok", "cycle_id": cycle.cycle_id, "day": cycle.day, "stage": "funding", **result})
        return 0 if result.get("status") in {"ok", "already_done"} else 2

    result = run_next(args.output_root,
                      stages=[args.stage] if args.stage else None,
                      collectors_per_slice=args.collectors)
    _print(result)
    return 0 if result.get("status") in {"ok", "cycle_complete", "stage_not_requested"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
