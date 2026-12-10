#!/usr/bin/env bash
# RIF cloud runner (GitHub Actions). Replaces the lab server's timer loop.
#
# One invocation advances the cycle slice by slice until the cycle completes or a
# slice fails, then publishes ui_snapshot/ and pushes it. Cycle state lives in
# outputs/, which the workflow carries between runs with actions/cache, so a run
# that stops part-way is resumed by the next one.
#
#   bash deploy/actions_cycle.sh          # from the repository root
#
# Environment:
#   RIF_BRANCH          branch to push the snapshot to (default main)
#   RIF_MAX_SLICES      most slices in one run (default 12)
#   RIF_CYCLE_ARGS      extra run_cycle.py arguments, e.g. "--collectors 4"
#   RIF_CRASH_RETRIES   most retries of a slice killed by a signal (default 2)
#
# Exit codes: 0 ok (published or nothing new), 2 a slice failed (nothing pushed),
#             3 publishing or pushing failed.
set -uo pipefail

BRANCH="${RIF_BRANCH:-main}"
MAX_SLICES="${RIF_MAX_SLICES:-12}"
RIF_CYCLE_ARGS="${RIF_CYCLE_ARGS:-}"
CRASH_RETRIES="${RIF_CRASH_RETRIES:-2}"
LOG_DIR="logs"
export PYTHONUTF8=1
# Print every thread's Python stack if native code crashes the interpreter.
export PYTHONFAULTHANDLER=1

log() { printf '%s | %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*"; }

mkdir -p "$LOG_DIR"
head_before="$(git rev-parse HEAD)"
log "code at $head_before"
python run_cycle.py --status || true

# The runner prints its result as an indented JSON object after any log output;
# read the status from the last top-level object in the slice's stdout.
slice_status() {
    python - "$1" <<'PY'
import json, sys
lines = open(sys.argv[1], encoding="utf-8", errors="replace").read().splitlines()
starts = [i for i, line in enumerate(lines) if line == "{"]
try:
    print(json.loads("\n".join(lines[starts[-1]:])).get("status", "unknown"))
except Exception:
    print("unknown")
PY
}

slices_ok=0
failed=0
crashes=0
for i in $(seq 1 "$MAX_SLICES"); do
    out="$LOG_DIR/slice-$i.json"
    log "slice $i: python run_cycle.py $RIF_CYCLE_ARGS"
    # shellcheck disable=SC2086
    python run_cycle.py $RIF_CYCLE_ARGS > "$out"
    code=$?
    cat "$out"
    status="$(slice_status "$out")"
    log "slice $i: exit $code, status $status"
    # An exit code of 128 or more means a signal killed the process (observed:
    # "double free or corruption", exit 134, while collectors ran in parallel).
    # Cycle state is saved, so running again resumes the unfinished stage.
    # Ordinary errors (exit 1..127) still fail at once.
    if [ "$code" -ge 128 ] && [ "$crashes" -lt "$CRASH_RETRIES" ]; then
        crashes=$((crashes + 1))
        log "slice $i crashed; retrying ($crashes of $CRASH_RETRIES)"
        continue
    fi
    if [ "$code" -ne 0 ]; then
        failed=1
        break
    fi
    if [ "$status" = "cycle_complete" ]; then
        break
    fi
    slices_ok=$((slices_ok + 1))
done
python run_cycle.py --status || true

if [ "$failed" = "1" ]; then
    log "a slice failed; nothing is published, the next run resumes the cycle"
    exit 2
fi
newest="$(ls -1dt outputs/pipeline_run/cycle-*/ 2>/dev/null | head -1 | xargs -r basename)"
if [ "$slices_ok" = "0" ]; then
    # Nothing new ran, but an earlier run may have finished a cycle and failed to
    # push it; publish that one instead of losing it.
    if [ -z "$newest" ] || [ -d "ui_snapshot/cycles/$newest" ]; then
        log "no slice ran and the newest cycle is already published; nothing to do"
        exit 0
    fi
    log "no slice ran, but $newest was never published; publishing it now"
fi

# The pipeline should only write outputs/ and logs/; show anything else it touched.
log "working tree before publishing:"
git status --short -- . ':!ui_snapshot' | head -20

# Snapshot commits are authored as the repository owner (override with
# RIF_GIT_NAME / RIF_GIT_EMAIL).
git config user.name  "${RIF_GIT_NAME:-Giresh-458}"
git config user.email "${RIF_GIT_EMAIL:-gireshvelaga@gmail.com}"
if ! result="$(bash deploy/publish_snapshot.sh "$head_before" | tail -1)"; then
    log "publishing the snapshot failed"
    exit 3
fi
case "$result" in
    committed*) ;;
    *) log "snapshot unchanged; nothing to push"; exit 0 ;;
esac

# Someone may have pushed code while the pipeline ran. The snapshot commit only
# touches ui_snapshot/, so rebasing it onto the new head is safe.
for attempt in 1 2 3; do
    if git push --quiet origin "HEAD:$BRANCH"; then
        log "published ${result#committed } to origin/$BRANCH"
        exit 0
    fi
    log "push attempt $attempt failed; rebasing onto origin/$BRANCH"
    # --autostash: files the pipeline rewrote in the checkout must not block it.
    if ! { git fetch --quiet origin "$BRANCH" && git rebase --quiet --autostash "origin/$BRANCH"; }; then
        git rebase --abort 2>/dev/null
    fi
done
log "push failed; the cycle stays in the saved state and the next run publishes it"
exit 3
