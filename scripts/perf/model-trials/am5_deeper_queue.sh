#!/usr/bin/env bash
# Deeper trial 2026-12-03, am5: one speed/VRAM turn per model (turn.sh: Whisper int8 resident, cold load, 3 warm repeats of
# the speed passage, fragments 0-11) and one pronunciation probe per model (pron_turn.sh), each through run_any.sh
# (dmesg check, the three GPU locks, the commit gate). A deferred turn (exit 96-99) waits 120 s and tries again.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
: "${SCRATCH_ROOT:?}"
export RUNS=${RUNS:-$SCRATCH_ROOT/model-trials/runs-deeper}
one() {
  for t in 1 2 3 4 5 6; do
    echo "AM5 $* try $t $(date -u +%T)"
    "$here/run_any.sh" "$@"; rc=$?
    case $rc in 0) echo "AM5 OK $*"; sleep 20; return 0 ;; 96|97|99) echo "DEFER rc=$rc"; sleep 120 ;; *) echo "AM5 FAIL rc=$rc $*"; return $rc ;; esac
  done
}
for m in voxcpm2 qwen3-1.7b; do one turn.sh "$m" en-peter-yearsley 0 12 3 300; done
for m in voxcpm2 qwen3-1.7b; do one pron_turn.sh "$m"; done
echo AM5-QUEUE-END
