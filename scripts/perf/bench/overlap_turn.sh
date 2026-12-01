#!/bin/sh
# One GPU turn for perf-pipeline items 5 and 6, run under both locks (homelab's first):
#   flock -w 7200 <homelab lock> flock -w 7200 $FOLIVOX_PERF_DIR/perf-gpu.lock \
#     sh overlap_turn.sh <sandbox dir> <studio header file> "<command> <args>" ...
# command: bench <mode> <label> (bench_overlap.py), check <whisper|selftest> <label> (gpu_checks.py).
# Health check first (dmesg dxg errors); before each run the studio must be idle (its job list, and no audio.cpp server or
# render process in the studio's container). Never prints the header file.
# The sandbox container (PERF_CONTAINER, default perf-overlap-sandbox) mounts <sandbox dir> at /sb and this checkout at
# /w. FOLIVOX_STUDIO_URL (http://localhost:8765) and FOLIVOX_STUDIO_CONTAINER (narrate-folivox-1) name the studio.
sb="$1"; hdr="$2"; shift 2
ctr=${PERF_CONTAINER:-perf-overlap-sandbox}; studio=${FOLIVOX_STUDIO_CONTAINER:-narrate-folivox-1}
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "GPU-UNHEALTHY dmesg=$n"; exit 4; }
echo "turn start $(date -u +%H:%M:%S) dmesg=0"
for item in "$@"; do
  set -- $item
  out=$(curl -s -m 10 -H @"$hdr" ${FOLIVOX_STUDIO_URL:-http://localhost:8765}/api/v2/jobs) || { echo "STUDIO UNREACHABLE before $3: stopping"; break; }
  echo "$out" | python3 -I -c 'import json,sys; j=json.load(sys.stdin).get("jobs",[]); sys.exit(1 if [x for x in j if x.get("state") not in ("done","error","cancelled","failed")] else 0)' \
    || { echo "STUDIO BUSY before $3: stopping this turn"; break; }
  if docker top "$studio" -eo pid,args | grep -q -E 'audiocpp_server|spawn_main'; then
    echo "STUDIO BUSY before $3: stopping this turn"; break
  fi
  case "$1" in
    bench) rm -rf "$sb/runs/$3"
      line=$(docker exec --user 1000:1000 -e PATH=/sb/shim:/opt/folivox/bin:/usr/local/bin:/usr/bin:/bin \
        -e NVSMI_LOG=/sb/runs/$3.nvsmi -e FOLIVOX_SYNTH_TIMEOUT=0 "$ctr" \
        /opt/folivox/bin/python /w/scripts/perf/bench/bench_overlap.py "$2" "$3" /sb/runs 2>&1 | tail -1);;
    check)
      line=$(docker exec --user 1000:1000 -e PATH=/sb/shim:/opt/folivox/bin:/usr/local/bin:/usr/bin:/bin \
        -e NVSMI_LOG=/sb/runs/$3.nvsmi -e XDG_DATA_HOME=/sb/share "$ctr" \
        /opt/folivox/bin/python /w/scripts/perf/gpu/gpu_checks.py "$2" 2>&1 | tail -1);;
    *) echo "unknown $1"; break;;
  esac
  echo "$3 $line"
  case "$line" in '{'*) ;; *) echo "RUN FAILED $3: stopping this turn"; break;; esac
done
docker top "$ctr" -eo pid,args | grep -E 'audiocpp_server|spawn_main' || echo no-gpu-process-left
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
echo "turn end $(date -u +%H:%M:%S) dmesg=$n"
