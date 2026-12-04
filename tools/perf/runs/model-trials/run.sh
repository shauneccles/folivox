#!/usr/bin/env bash
# Model trials 2026-12-02: one turn under the three GPU locks in order, then the commit gate inside them (one heavy
# step at a time, Windows commit under 85 %), with the dmesg check first (protocol.md). The GPU locks come first so a
# turn waiting on a long GPU tenant never holds the gate's heavy lock.
#   run.sh MODEL VOICE START END SPEED [BUDGET]
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
: "${SCRATCH_ROOT:?set SCRATCH_ROOT to the session scratch folder (commit-gate.sh, perf-gpu.lock)}"
S=$SCRATCH_ROOT
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "GPU-HEALTH-FAIL dmesg=$n"; exit 98; }
exec flock -w 7200 "$HOME/.local/state/homelab/am5-gpu.lock" \
  flock -w 7200 "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" \
  flock -w 7200 "$S/perf-gpu.lock" \
  "$S/commit-gate.sh" "$here/turn.sh" "$@"
