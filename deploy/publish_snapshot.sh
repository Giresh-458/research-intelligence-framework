#!/usr/bin/env bash
# Publish the newest pipeline run from outputs/ into ui_snapshot/ and commit it.
#
# Shared by deploy/server_run.sh (lab server) and deploy/actions_cycle.sh (GitHub
# Actions), so both publish exactly the same files. It never pushes: the caller
# decides how to push and what to do when that fails.
#
#   bash deploy/publish_snapshot.sh <code commit>     # run from the repository root
#
# Logs go to stderr. The last stdout line is "committed <run_id>" or
# "unchanged <run_id>". Exit codes: 0 ok, 3 nothing to publish or git failed.
set -uo pipefail

SNAPSHOT_REL="ui_snapshot/latest"
head_before="${1:?usage: publish_snapshot.sh <code commit>}"

log() { printf '%s | %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*" >&2; }
die() { log "ERROR: $*"; exit "${2:-3}"; }

# Publish the cycle that is currently open. Cycles are never overwritten: each
# one gets its own directory under ui_snapshot/cycles/, and ui_snapshot/latest/
# is refreshed to point the UI at the active cycle.
cycle_dir="$(ls -1dt outputs/pipeline_run/cycle-*/ 2>/dev/null | head -1 | xargs -r basename)"
if [ -n "$cycle_dir" ]; then
    run_id="${cycle_dir#cycle-}"
    publish_root="$SNAPSHOT_REL"
    cycle_snapshot="ui_snapshot/cycles/cycle-$run_id"
else
    run_id="$(ls -1dt outputs/pipeline_run/*/ 2>/dev/null | head -1 | xargs -r basename)"
    publish_root="$SNAPSHOT_REL"
    cycle_snapshot=""
fi
[ -n "$run_id" ] || die "no run directory was produced"
if [ -n "$cycle_snapshot" ]; then
    publish_root="$cycle_snapshot"
    log "publishing cycle $run_id into $cycle_snapshot (and refreshing $SNAPSHOT_REL)"
else
    log "publishing run $run_id into $SNAPSHOT_REL"
    rm -rf "$SNAPSHOT_REL"   # legacy single-run layout: safe to replace
fi
mkdir -p "$publish_root"

source_root="outputs/pipeline_run/cycle-$run_id"
[ -d "$source_root" ] || source_root="outputs/pipeline_run/$run_id"

copy_one() {  # copy_one <source root> <dest root> <relative path>
    local src="$1/$3" dest="$2/$3"
    if [ -e "$src" ]; then
        mkdir -p "$(dirname "$dest")"
        # Replace, never merge: `cp -R dir existing-dir` would nest the copy as
        # existing-dir/dir (the old intermediate/funding/funding duplicates).
        rm -rf "$dest"
        cp -R "$src" "$dest"
    fi
}

publish_to() {  # publish_to <dest root> <source root>
    local dest="$1" src="$2"
    copy_one "$src" "$dest" workflow/cycle_state.json
    copy_one "$src" "$dest" workflow/cycle_report.json
    copy_one "$src" "$dest" workflow/pipeline_progress.json
    copy_one "$src" "$dest" workflow/pipeline_summary.json
    copy_one "$src" "$dest" workflow/funding_selection.json
    copy_one "$src" "$dest" workflow/collect_last_slice.json
    copy_one "$src" "$dest" intermediate/funding
    for call_dir in "$src"/calls/*/; do
        [ -d "$call_dir" ] || continue
        call="$(basename "$call_dir")"
        for rel in workflow/selected_funding_call.json \
                   workflow/mission_relevance_gate.json \
                   workflow/pipeline_report.json \
                   workflow/pipeline_manifest.json \
                   normalized/records.json \
                   synthesis/generated \
                   ideas \
                   proposals; do
            copy_one "$call_dir" "$dest/calls/$call" "$rel"
        done
    done
    {
      echo "run_id: $run_id"
      echo "commit: $head_before"
      echo "published_at: $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
    } > "$dest/README.txt"
}

publish_to "$publish_root" "$source_root"
if [ -n "$cycle_snapshot" ]; then
    # Rebuild "latest" from the active cycle so calls from older cycles do not
    # linger in it (the cycles archive is never deleted).
    rm -rf "$SNAPSHOT_REL"
    mkdir -p "$SNAPSHOT_REL"
    publish_to "$SNAPSHOT_REL" "$source_root"
fi

git add -A "$SNAPSHOT_REL" ${cycle_snapshot:+"$cycle_snapshot"} || die "git add failed"
if git diff --cached --quiet; then
    log "snapshot unchanged; nothing to commit"
    echo "unchanged $run_id"
    exit 0
fi
git commit --quiet -m "Run snapshot $run_id" || die "git commit failed"
echo "committed $run_id"
