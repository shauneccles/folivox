#!/usr/bin/env bash
# Model trials 2026-12-02 (owner-only models): one turn under the three locks in order, the dmesg check first.
#   run_owner.sh MODEL VOICE START END SPEED [BUDGET]
set -uo pipefail
: "${BIG_SCRATCH:?BIG_SCRATCH: the large scratch folder of this session (model-trials/, model-weights/, the gate and the perf lock)}"
here=$(cd "$(dirname "$0")" && pwd)
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "GPU-HEALTH-FAIL dmesg=$n"; exit 98; }
# the three GPU locks first, then the commit gate inside them (one heavy step at a time, Windows commit under 85%), so a
# turn waiting for the GPU never holds the gate's lock
exec flock -w 7200 "$HOME/.local/state/homelab/am5-gpu.lock" \
  flock -w 7200 "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" \
  flock -w 7200 "$BIG_SCRATCH/perf-gpu.lock" \
  "$BIG_SCRATCH/commit-gate.sh" \
  "$here/turn_owner.sh" "$@"
