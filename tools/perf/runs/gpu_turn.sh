#!/usr/bin/env bash
# One GPU turn under the three locks in their order (am5-gpu, hs-decide-gpu, perf-gpu), after the dxg health check,
# waiting while hs-decide containers or a studio render run. Usage: tools/perf/runs/gpu_turn.sh <command> [args...]
set -u
bad=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$bad" = 0 ] || { echo "GPU health check failed: $bad dxg errors; no GPU work"; exit 2; }
inner() {
  while docker ps --format '{{.Names}}' | grep -q '^hs-decide'; do echo "$(date +%T) hs-decide running; waiting"; sleep 30; done
  while docker top narrate-folivox-1 -eo pid,args 2>/dev/null | grep -q audiocpp_server; do echo "$(date +%T) studio render; waiting"; sleep 30; done
  echo "$(date +%T) locks held: $*"
  "$@"
  rc=$?
  echo "$(date +%T) turn done rc=$rc"
  return $rc
}
export -f inner
flock -w 7200 "$HOME/.local/state/homelab/am5-gpu.lock" \
  flock -w 7200 "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" \
  flock -w 7200 "${BIG_SCRATCH:?}/perf-gpu.lock" bash -c 'inner "$@"' _ "$@"
