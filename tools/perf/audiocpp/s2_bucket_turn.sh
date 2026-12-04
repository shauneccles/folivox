#!/usr/bin/env bash
# Fish S2 bucketed attention (2026-12-02): one GPU turn in the s2-bucket sandbox, under the three GPU locks.
# Usage: FOLIVOX_JOBS_HEADER=<hdr file> tools/perf/audiocpp/s2_bucket_turn.sh LABEL 'check args' [LABEL 'check args' ...]
#
# Each LABEL runs "python /batch/${CHECK:-s2_bucket_check.py} <check args>" inside the running container s2-bucket-sandbox
# (homelab/folivox:fork, the weights read-only from model-weights/, never the studio's volume, --network none, the builds
# and results under /sb), with NCCL from the image on LD_LIBRARY_PATH. Exit 75 (deferred) when dmesg shows a dxg bridge
# failure, a studio job is active, an audiocpp_server runs in the studio, or an hs-decide container runs. One nvidia-smi
# sample at the start and one at the end; nothing polls it. Each check has a hard limit inside the container
# (GPU_LIMIT seconds, 540 by default), so it ends before the locks drop, and no server outlives the turn. With
# SB_IMAGE set, the sandbox is created after the locks are taken (--memory 16g, SB_MOUNTS) and removed at the end.
# Set COMMIT_GATE to the commit gate script when one is in force: it runs inside the locks.
set -uo pipefail
SB=${SB:-s2-bucket-sandbox}
SCRATCH=${BIG_SCRATCH:?}
LOCKS=("$HOME/.local/state/homelab/am5-gpu.lock" "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" "$SCRATCH/perf-gpu.lock")
hdr=${FOLIVOX_JOBS_HEADER:?set FOLIVOX_JOBS_HEADER to the jobs API header file}
NCCL=/opt/folivox/lib/python3.11/site-packages/nvidia/nccl/lib

busy() {
  local n
  n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
  [ "$n" = 0 ] || { echo "dmesg: $n dxg bridge failure lines"; return 0; }
  local jobs
  jobs=$(curl -s -m 10 -H "@$hdr" http://localhost:8765/api/v2/jobs) || { echo "jobs API did not answer"; return 0; }
  echo "$jobs" | python3 -I -c 'import json,sys; a=[j.get("id") for j in json.load(sys.stdin).get("jobs",[]) if j.get("state") not in ("done","error","cancelled","failed")]; sys.exit(1 if a else 0)' \
    || { echo "studio job active (or the jobs API refused the header)"; return 0; }
  docker top narrate-folivox-1 -eo pid,args | grep -q audiocpp_server && { echo "audiocpp_server in the studio"; return 0; }
  docker ps --format '{{.Names}}' | grep -q '^hs-decide' && { echo "hs-decide container running"; return 0; }
  return 1
}

if [ "${1:-}" != "--locked" ]; then
  if why=$(busy); then echo "DEFER (before locks): $why"; exit 75; fi
  # The commit gate (COMMIT_GATE, when one is in force) goes inside the locks, so a wait for the GPU never holds it.
  exec flock -w 7200 "${LOCKS[0]}" flock -w 7200 "${LOCKS[1]}" flock -w 7200 "${LOCKS[2]}" ${COMMIT_GATE:-} "$0" --locked "$@"
fi
shift
if why=$(busy); then echo "DEFER (inside locks): $why"; exit 75; fi
echo "LOCKED $(date -u +%FT%TZ)"
if [ -n "${SB_IMAGE:-}" ]; then
  # A sandbox for this turn only (SB_MOUNTS: extra docker run arguments), removed when the turn ends.
  # shellcheck disable=SC2086
  docker run -d --name "$SB" --gpus all --memory 16g --user 1000:1000 --ulimit core=0 --network none \
    --cgroup-parent=studio.slice --entrypoint sleep ${SB_MOUNTS:-} "$SB_IMAGE" infinity >/dev/null || exit 1
  trap 'docker rm -f "$SB" >/dev/null 2>&1' EXIT
fi
nvidia-smi --query-gpu=memory.used,power.draw,clocks.sm --format=csv,noheader | sed 's/^/GPU start: /'
rc=0
while [ $# -ge 2 ]; do
  label=$1 args=$2; shift 2
  if why=$(busy); then echo "DEFER before $label: $why"; rc=75; break; fi
  echo "=== $label $(date -u +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
  # shellcheck disable=SC2086
  docker exec -e LD_LIBRARY_PATH="$NCCL" "$SB" timeout -k 10 "${GPU_LIMIT:-540}" /opt/folivox/bin/python "/batch/${CHECK:-s2_bucket_check.py}" $args || rc=$?
  for pid in $(docker top "$SB" -eo pid,args 2>/dev/null | awk '/audiocpp_server/ && !/awk/ {print $1}'); do
    kill "$pid" 2>/dev/null && echo "stopped a leftover audiocpp_server ($pid)"
  done
done
nvidia-smi --query-gpu=memory.used,power.draw,clocks.sm --format=csv,noheader | sed 's/^/GPU end: /'
echo "DONE $(date -u +%FT%TZ) rc=$rc"
exit $rc
