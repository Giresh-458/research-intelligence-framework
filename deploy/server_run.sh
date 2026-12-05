#!/usr/bin/env bash
# RIF lab-server runner.
#
# The lab server is the ONLY place the pipeline runs (it needs the local LLM/GPU).
# The Streamlit UI is hosted elsewhere and can only read committed files, so this
# script publishes each successful run into a tracked snapshot and pushes it.
#
#   git pull  ->  run_pipeline.py (local Ollama)  ->  ui_snapshot/latest/  ->  git push
#
# Run it from the timer (see deploy/systemd/). Exit codes:
#   0  nothing to do, or a run succeeded and was published
#   1  preflight failed (nothing was run)
#   2  the pipeline failed (nothing was pushed; the UI keeps the last good run)
#   3  the run succeeded but publishing/pushing failed
set -uo pipefail

RIF_DIR="${RIF_DIR:-/opt/rif}"
BRANCH="${RIF_BRANCH:-main}"
REMOTE="${RIF_REMOTE:-origin}"
LOCK_FILE="${RIF_LOCK_FILE:-/tmp/rif-run.lock}"
# Machine-local state, deliberately OUTSIDE the repository so it is never committed
# and never shows up in `git status`.
STATE_DIR="${RIF_STATE_DIR:-${HOME:-/tmp}/.rif}"
MARKER="${RIF_LAST_RUN_MARKER:-$STATE_DIR/last_run_commit}"
SNAPSHOT_REL="ui_snapshot/latest"
LOG_DIR="${RIF_LOG_DIR:-$RIF_DIR/logs}"
DRY_RUN="${RIF_DRY_RUN:-0}"
FORCE="${RIF_FORCE:-0}"
LOCK_MAX_AGE_HOURS="${RIF_LOCK_MAX_AGE_HOURS:-6}"
# Extra CLI arguments passed to run_cycle.py on every slice, e.g.
#   RIF_CYCLE_ARGS="--collectors 4"   -> at most four collectors per slice
RIF_CYCLE_ARGS="${RIF_CYCLE_ARGS:-}"
# How often an open cycle may take a stage-slice, independent of code changes.
# A seven-day cycle needs several slices per day; without this, nothing advances
# the cycle after its first publish (every later tick sees "only ui_snapshot
# changed" and exits).
SLICE_INTERVAL_HOURS="${RIF_SLICE_INTERVAL_HOURS:-4}"
LAST_SLICE_MARKER="$STATE_DIR/last_slice_at"

log() { printf '%s | %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*"; }
die() { log "ERROR: $*"; exit "${2:-1}"; }
run() { if [ "$DRY_RUN" = "1" ]; then log "DRY-RUN would: $*"; else "$@"; fi; }

cd "$RIF_DIR" 2>/dev/null || die "RIF_DIR not found: $RIF_DIR"

# ---------------------------------------------------------------- lock
# Read the previous holder BEFORE opening the lock file: a truncating open would
# otherwise erase the PID we need for stale-lock recovery.
command -v flock >/dev/null || die "flock is missing (install util-linux)"
previous_holder="$(head -1 "$LOCK_FILE" 2>/dev/null || true)"
previous_pid="${previous_holder%% *}"
# Append, never truncate, so a crash leaves the PID visible to the next run.
exec 9>>"$LOCK_FILE" || die "cannot open lock file $LOCK_FILE"
if ! flock -n 9; then
    if [ -n "$previous_pid" ] && [ -d "/proc/$previous_pid" ]; then
        log "another run is in progress (pid $previous_pid); exiting"
        exit 0
    fi
    age_hours=0
    if [ -f "$LOCK_FILE" ]; then
        age_hours=$(( ( $(date +%s) - $(stat -c %Y "$LOCK_FILE") ) / 3600 ))
    fi
    if [ "$age_hours" -ge "$LOCK_MAX_AGE_HOURS" ]; then
        log "clearing stale lock from pid ${previous_pid:-unknown} (${age_hours}h old, process is gone)"
        : > "$LOCK_FILE"
        exec 9>>"$LOCK_FILE"
        flock -n 9 || die "could not take the lock after clearing it"
    else
        die "lock held by pid ${previous_pid:-unknown}, which is gone, but only ${age_hours}h old; retry on the next tick"
    fi
fi
printf '%s %s\n' "$$" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" >> "$LOCK_FILE"
trap 'rm -f "$LOCK_FILE"' EXIT

mkdir -p "$LOG_DIR" "$(dirname "$MARKER")"

# ---------------------------------------------------------------- preflight
command -v git >/dev/null || die "git is not installed"
[ -x "$RIF_DIR/.venv/bin/python" ] || die "missing venv: $RIF_DIR/.venv/bin/python"
PY="$RIF_DIR/.venv/bin/python"

ollama_url="${OLLAMA_HOST:-http://127.0.0.1:11434}"
ollama_url="${ollama_url%/}"
model="$(sed -n 's/^model:[[:space:]]*//p' config.yaml | head -1 | tr -d '"'"'"' ')"
[ -n "$model" ] || die "no model configured in config.yaml"
curl -fsS --max-time 5 "$ollama_url/api/tags" >/dev/null 2>&1 \
    || die "local LLM is not answering at $ollama_url (start ollama before the run)"
curl -fsS --max-time 5 "$ollama_url/api/tags" 2>/dev/null | grep -q "\"${model%%:*}" \
    || die "model '$model' is not installed in Ollama (ollama pull $model)"
free_kb="$(df -Pk "$RIF_DIR" | awk 'NR==2 {print $4}')"
[ "${free_kb:-0}" -gt 2097152 ] || die "less than 2 GB free disk in $RIF_DIR"
log "preflight ok (model=$model, free=${free_kb}kB)"

# ---------------------------------------------------------------- fetch
run git fetch --quiet "$REMOTE" "$BRANCH" || die "git fetch failed (check the deploy key)"
local_head="$(git rev-parse HEAD)"
remote_head="$(git rev-parse "$REMOTE/$BRANCH" 2>/dev/null || echo "")"
[ -n "$remote_head" ] || die "cannot resolve $REMOTE/$BRANCH"

if [ "$FORCE" != "1" ] && [ -f "$MARKER" ]; then
    last="$(cat "$MARKER" 2>/dev/null || true)"
    code_changed=1
    if [ "$last" = "$remote_head" ]; then
        code_changed=0
    elif [ -n "$last" ] && git diff --name-only "$last" "$remote_head" >/dev/null 2>&1; then
        # Ignore the bot's own snapshot commits: they are output, not code.
        changed="$(git diff --name-only "$last" "$remote_head" | grep -v '^ui_snapshot/' || true)"
        [ -z "$changed" ] && code_changed=0
    else
        local_files="$(git ls-tree -r --name-only "$local_head" | grep -v '^ui_snapshot/' | sort)"
        remote_files="$(git ls-tree -r --name-only "$remote_head" | grep -v '^ui_snapshot/' | sort)"
        if [ -n "$local_head" ] && [ "$local_files" = "$remote_files" ]; then
            code_changed=0
        fi
    fi

    # An open cycle keeps advancing on its own clock even when no code changed;
    # otherwise a seven-day cycle would stop after its first slice.
    cycle_due=0
    if [ -d outputs/pipeline_run ]; then
        if ls -d outputs/pipeline_run/cycle-*/ >/dev/null 2>&1; then
            if [ -f "$LAST_SLICE_MARKER" ]; then
                last_slice="$(cat "$LAST_SLICE_MARKER" 2>/dev/null || echo 0)"
                age_h=$(( ( $(date +%s) - last_slice ) / 3600 ))
                [ "$age_h" -ge "$SLICE_INTERVAL_HOURS" ] && cycle_due=1
            else
                cycle_due=1
            fi
        fi
    fi

    if [ "$code_changed" = "0" ] && [ "$cycle_due" = "0" ]; then
        log "no new code and no slice due; nothing to do"
        exit 0
    fi
    [ "$code_changed" = "1" ] && log "code changed since the last run; running"
    [ "$code_changed" = "0" ] && [ "$cycle_due" = "1" ] && log "no code change, but a cycle slice is due"
fi

run git pull --ff-only --quiet "$REMOTE" "$BRANCH" || die "git pull failed; the working tree is not clean"
head_before="$(git rev-parse HEAD)"
log "running the pipeline at $head_before"

# ---------------------------------------------------------------- run
stamp="$(date -u '+%Y%m%dT%H%M%SZ')"
log_file="$LOG_DIR/rif-cycle-$stamp.log"
set -o pipefail
if [ "$DRY_RUN" = "1" ]; then
    log "DRY-RUN would: PYTHONUTF8=1 $PY run_cycle.py $RIF_CYCLE_ARGS"
    exit 0
fi

# Advance the week-long cycle by one stage-slice. The cycle keeps its own state,
# so repeated invocations continue where the previous one stopped instead of
# starting a new run. A single-stage escape hatch stays available for testing.
if [ "${RIF_SINGLE_RUN:-0}" = "1" ]; then
    log "single-run mode: running the full pipeline once"
    PYTHONUTF8=1 "$PY" run_pipeline.py 2>&1 | tee "$log_file"
else
    log "advancing the weekly cycle"
    # shellcheck disable=SC2086
    PYTHONUTF8=1 "$PY" run_cycle.py $RIF_CYCLE_ARGS 2>&1 | tee "$log_file"
fi
status="${PIPESTATUS[0]}"
log "pipeline exit status $status (log: $log_file)"
if [ "$status" -ne 0 ]; then
    log "this slice did not succeed; publishing whatever the cycle has so far is skipped"
    exit 2
fi
# The slice happened; remember when, so the next one waits SLICE_INTERVAL_HOURS.
date +%s > "$LAST_SLICE_MARKER" 2>/dev/null || true

# ---------------------------------------------------------------- publish
# deploy/publish_snapshot.sh copies the open cycle into ui_snapshot/ and commits
# it; the same script publishes the GitHub Actions runs (deploy/actions_cycle.sh).
if ! publish_result="$(bash "$RIF_DIR/deploy/publish_snapshot.sh" "$head_before" | tail -1)"; then
    die "publishing the snapshot failed" 3
fi
case "$publish_result" in
    committed*)
        if ! git push --quiet "$REMOTE" "HEAD:$BRANCH"; then
            log "push failed; the snapshot stays local and will be retried"
            exit 3
        fi
        log "published ${publish_result#committed } to $REMOTE/$BRANCH"
        ;;
    *)
        log "snapshot unchanged; nothing to push"
        ;;
esac
echo "$head_before" > "$MARKER"
log "done"
