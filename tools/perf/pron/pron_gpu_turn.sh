#!/bin/sh
# Pronunciation in context spike (2026-12-01): one GPU turn in the sandbox, under the three GPU locks, in order.
#   sh tools/perf/pron/pron_gpu_turn.sh <log name> <python args...>
#   sh tools/perf/pron/pron_gpu_turn.sh lat-cv3 /w/tools/perf/pron/pron_context_bench.py --engine cosyvoice3 --book /sb/books/berens.txt --out /sb/runs/lat-cosyvoice3.json
# The three GPU locks are GPU_LOCK_1, GPU_LOCK_2 and GPU_LOCK_3 (required), taken in that order.
# The dmesg health count must be 0 before the turn starts; the log goes to $SANDBOX/runs/<log name>.log.
SANDBOX=${SANDBOX:-$HOME/.local/share/folivox-sandboxes/pron-in-context-sandbox}
[ $# -ge 2 ] || { echo "usage: GPU_LOCK_1=<lock> GPU_LOCK_2=<lock> GPU_LOCK_3=<lock> sh $0 <log name> <python args...>" >&2; exit 2; }
: "${GPU_LOCK_1:?set GPU_LOCK_1, GPU_LOCK_2 and GPU_LOCK_3 to the three GPU lock files, taken in that order}"
: "${GPU_LOCK_2:?set GPU_LOCK_2 to the second GPU lock file}"
: "${GPU_LOCK_3:?set GPU_LOCK_3 to the third GPU lock file}"
name=$1; shift
exec flock -w 7200 "$GPU_LOCK_1" \
  flock -w 7200 "$GPU_LOCK_2" \
  flock -w 7200 "$GPU_LOCK_3" \
  sh -c '
n=$(dmesg | grep -c -E "create_process failed|did not find packet|iospace_region failed")
[ "$n" = 0 ] || { echo "GPU-UNHEALTHY dmesg=$n"; exit 4; }
echo "turn start $(date -u +%H:%M:%S)"
docker exec --user 1000:1000 -e FOLIVOX_NATIVE_DIR=/sb/native-root -e LD_LIBRARY_PATH=/opt/folivox/lib/python3.11/site-packages/nvidia/cublas/lib:/opt/folivox/lib/python3.11/site-packages/nvidia/cudnn/lib ${CONTAINER:-pron-in-context-sandbox} timeout 570 python "$@"
rc=$?
n=$(dmesg | grep -c -E "create_process failed|did not find packet|iospace_region failed")
echo "turn end $(date -u +%H:%M:%S) rc=$rc dmesg=$n"
' turn "$@" > "$SANDBOX/runs/$name.log" 2>&1
