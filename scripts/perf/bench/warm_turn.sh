#!/bin/sh
# One GPU turn for bench_warm.py, run under both locks (homelab's first):
#   flock -w 7200 <homelab lock> flock -w 7200 $FOLIVOX_PERF_DIR/perf-gpu.lock \
#     sh warm_turn.sh <sandbox dir> "<mode> <label>" ...
# The sandbox container (PERF_CONTAINER, default perf-warm-sandbox) mounts <sandbox dir> at /sb and this checkout at /w.
# FOLIVOX_STUDIO_CONTAINER: the studio's container (default narrate-folivox-1).
# Health check first (dmesg dxg errors, one nvidia-smi); before each run the studio must be idle (no audio.cpp server
# and no render process in narrate-folivox-1).
sb="$1"; shift
ctr=${PERF_CONTAINER:-perf-warm-sandbox}; studio=${FOLIVOX_STUDIO_CONTAINER:-narrate-folivox-1}
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "GPU-UNHEALTHY dmesg=$n"; exit 4; }
nvidia-smi --query-gpu=memory.used --format=csv,noheader >/dev/null 2>&1 || { echo "GPU-UNHEALTHY nvidia-smi"; exit 4; }
echo "turn start $(date -u +%H:%M:%S)"
for pair in "$@"; do
  set -- $pair
  if docker top "$studio" -eo pid,args | grep -q -E 'audiocpp_server|spawn_main'; then
    echo "STUDIO BUSY before $2: stopping this turn"; break
  fi
  rm -rf "$sb/runs/$2"
  line=$(docker exec --user 1000:1000 -e PATH=/sb/shim:/opt/folivox/bin:/usr/local/bin:/usr/bin:/bin \
    -e NVSMI_LOG=/sb/runs/$2.nvsmi "$ctr" /opt/folivox/bin/python /w/scripts/perf/bench/bench_warm.py \
    "$1" "$2" /sb/runs 2>&1 | tail -1)
  echo "$line"
  case "$line" in '{'*) ;; *) echo "RUN FAILED $2: stopping this turn"; break;; esac
done
docker top "$ctr" -eo pid,args | grep audiocpp_server || echo no-server-left
echo "turn end $(date -u +%H:%M:%S)"
