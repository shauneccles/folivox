#!/usr/bin/env bash
# turn.sh PLAN.json OUT_DIR: the dmesg check, then turn.py under the three GPU locks, in order.
set -u
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "dmesg unhealthy ($n), not running"; exit 3; }
# the three GPU locks first, then the shared commit gate inside them (Windows commit under 85%, one heavy step at
# a time), so a turn waiting on a shared GPU lock never holds the gate's heavy lock
# WC_SCRATCH: the session scratch folder holding commit-gate.sh and perf-gpu.lock
exec flock -w 7200 "$HOME/.local/state/homelab/am5-gpu.lock" \
  flock -w 7200 "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" \
  flock -w 7200 "${WC_SCRATCH:?}/perf-gpu.lock" \
  "$WC_SCRATCH/commit-gate.sh" \
  python3 "$(dirname "$0")/turn.py" "$1" "$2"
