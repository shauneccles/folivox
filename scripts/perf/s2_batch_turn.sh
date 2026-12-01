#!/usr/bin/env bash
# S2 batching spike (2026-12-01): one GPU turn in the batch-spike sandbox, under the three GPU locks.
# Usage: FOLIVOX_JOBS_HEADER=<hdr file> scripts/perf/s2_batch_turn.sh LABEL 'harness args' [LABEL 'harness args' ...]
#
# Each LABEL runs "python /batch/s2_concurrency.py --out /sb/results/LABEL <harness args>" (or, when the args start
# with "bench:", the in-server batch micro-bench request in /batch/s2_batch_bench.py; with "repro:", the request-order
# repro /batch/s2_order_repro.py with the server's own folder and NCCL on LD_LIBRARY_PATH) inside the running container
# batch-spike-sandbox. Exit 75 (deferred) when dmesg shows a dxg bridge failure, a studio job is active, an
# audiocpp_server runs in the studio, or an hs-decide container runs. One nvidia-smi sample at the start and one at
# the end; nothing polls it. Requests have no timeout and nothing is killed.
set -uo pipefail
SB=${SB:-batch-spike-sandbox}
SCRATCH=${TALARIA_BIG_SCRATCH:?}
LOCKS=("$HOME/.local/state/homelab/am5-gpu.lock" "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" "$SCRATCH/perf-gpu.lock")
hdr=${FOLIVOX_JOBS_HEADER:?set FOLIVOX_JOBS_HEADER to the jobs API header file}

busy() {
  local n
  n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
  [ "$n" = 0 ] || { echo "dmesg: $n dxg bridge failure lines"; return 0; }
  local jobs
  jobs=$(curl -s -m 10 -H "@$hdr" http://localhost:8765/api/v2/jobs) || { echo "jobs API did not answer"; return 0; }
  echo "$jobs" | python3 -c 'import json,sys; a=[j.get("id") for j in json.load(sys.stdin).get("jobs",[]) if j.get("state") not in ("done","error","cancelled","failed")]; sys.exit(1 if a else 0)' \
    || { echo "studio job active"; return 0; }
  docker top narrate-folivox-1 -eo pid,args | grep -q audiocpp_server && { echo "audiocpp_server in the studio"; return 0; }
  docker ps --format '{{.Names}}' | grep -q '^hs-decide' && { echo "hs-decide container running"; return 0; }
  return 1
}

if [ "${1:-}" != "--locked" ]; then
  if why=$(busy); then echo "DEFER (before locks): $why"; exit 75; fi
  exec flock -w 7200 "${LOCKS[0]}" flock -w 7200 "${LOCKS[1]}" flock -w 7200 "${LOCKS[2]}" "$0" --locked "$@"
fi
shift
if why=$(busy); then echo "DEFER (inside locks): $why"; exit 75; fi
echo "LOCKED $(date -u +%FT%TZ)"
nvidia-smi --query-gpu=memory.used,power.draw,clocks.sm --format=csv,noheader | sed 's/^/GPU start: /'
rc=0
while [ $# -ge 2 ]; do
  label=$1 args=$2; shift 2
  if why=$(busy); then echo "DEFER before $label: $why"; rc=75; break; fi
  echo "=== $label $(date -u +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
  if [[ $args == repro:* ]]; then
    # shellcheck disable=SC2086
    docker exec -e LD_LIBRARY_PATH=/sb/bin/m-main:/opt/folivox/lib/python3.11/site-packages/nvidia/nccl/lib "$SB" \
      /opt/folivox/bin/python /batch/s2_order_repro.py --out "/sb/results/$label" ${args#repro:} || rc=$?
  elif [[ $args == bench:* ]]; then
    # shellcheck disable=SC2086
    docker exec "$SB" /opt/folivox/bin/python /batch/s2_batch_bench.py --out "/sb/results/$label" ${args#bench:} || rc=$?
  else
    # shellcheck disable=SC2086
    docker exec "$SB" /opt/folivox/bin/python /batch/s2_concurrency.py --out "/sb/results/$label" $args || rc=$?
  fi
done
nvidia-smi --query-gpu=memory.used,power.draw,clocks.sm --format=csv,noheader | sed 's/^/GPU end: /'
echo "DONE $(date -u +%FT%TZ) rc=$rc"
exit $rc
