#!/bin/sh
# Under the GPU locks: for each "label src" pair, check the studio guard, then run one bench_render.py render in the
# perf-pipeline sandbox; one JSON line each.
#   batch.sh HEADER_FILE "label src" ...
# src is a folder under the sandbox holding the code under test (PYTHONPATH=/sbw/src in the container).
# PERF_SANDBOX: the host folder mounted at /sbw (default $FOLIVOX_PERF_DIR/perf-pipeline-sandbox/gpu), holding
# bench_render.py, text/aesop_fragments.json, shim/nvidia-smi (gpu/nvidia-smi-shim.sh) and runs/.
# PERF_CONTAINER: the sandbox container (default perf-pipeline-sandbox).
here=$(cd "$(dirname "$0")" && pwd)
dir=${FOLIVOX_PERF_DIR:-${TALARIA_BIG_SCRATCH:-$HOME/.cache/folivox-perf}}
sb=${PERF_SANDBOX:-$dir/perf-pipeline-sandbox/gpu}
ctr=${PERF_CONTAINER:-perf-pipeline-sandbox}
hdr="$1"; shift
for pair in "$@"; do
  set -- $pair
  sh "$here/../gpu/guard.sh" "$hdr" || { echo "GUARD busy before $1"; exit 3; }
  rm -rf "$sb/runs/$1"
  line=$(docker exec --user 1000:1000 -e PYTHONPATH=/sbw/$2 -e PATH=/sbw/shim:/opt/folivox/bin:/usr/local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin -e NVSMI_LOG=/sbw/runs/$1.nvsmi -e FOLIVOX_SYNTH_TIMEOUT=0 "$ctr" /opt/folivox/bin/python /sbw/bench_render.py $1 /sbw/runs/$1 2>&1 | tail -1)
  echo "$line"
  case "$line" in '{'*) ;; *) echo "RUN FAILED $1: stopping this turn"; break;; esac
done
docker top "$ctr" -eo pid,args | grep audiocpp_server || echo no-server-left
