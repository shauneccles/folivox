#!/usr/bin/env bash
# One GPU turn under the three locks in their order (am5-gpu, hs-decide-gpu, perf-gpu), after the dxg health check,
# waiting while hs-decide containers or a studio render run. Usage: tools/perf/audiocpp/drama3-vram/gpu_turn.sh <command> [args...]
# Copy of tools/perf/runs/gpu_turn.sh (2026-12-04) that refuses only the "broken" dxg failures (the host refusing the VM's GPU
# work) and asks wsl-gpu check for its verdict: an "abandoned" call (did not find packet / wait_for_completion failed, a
# GPU call cut off by a kill, as wsl-gpu classes it) stays in dmesg until a reboot and kept the original from any turn.
set -u
bad=$(dmesg | grep -c -E 'create_process failed|iospace_region failed')
[ "$bad" = 0 ] || { echo "GPU health check failed: $bad broken dxg errors; no GPU work"; exit 2; }
# no wsl-gpu check here (2026-12-04): it runs nvidia-smi, which leaks 13 host objects a call (nvrm-leak); the caller
# compares dmesg's -512 / wait_for_completion / did-not-find-packet count before and after each turn instead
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
