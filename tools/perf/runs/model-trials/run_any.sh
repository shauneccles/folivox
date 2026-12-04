#!/usr/bin/env bash
# Deeper trial 2026-12-03: one am5 GPU turn of any script here, under the dmesg check, the three GPU locks in order and
# then the commit gate inside them (as run.sh, which runs turn.sh only).
#   run_any.sh SCRIPT ARGS...
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
: "${SCRATCH_ROOT:?set SCRATCH_ROOT to the session scratch folder (commit-gate.sh, perf-gpu.lock)}"
S=$SCRATCH_ROOT
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "GPU-HEALTH-FAIL dmesg=$n"; exit 98; }
script=$1; shift
exec flock -w 7200 "$HOME/.local/state/homelab/am5-gpu.lock" \
  flock -w 7200 "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" \
  flock -w 7200 "$S/perf-gpu.lock" \
  "$S/commit-gate.sh" "$here/$script" "$@"
