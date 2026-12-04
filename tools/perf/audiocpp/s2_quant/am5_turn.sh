#!/usr/bin/env bash
# Fish S2 Q6_K/Q4_K (plan item 13): the one paired speed and memory turn on am5 against q8_0. The three GPU locks
# first, then the commit gate inside them, with the dmesg check, then trial_quant.py in a fresh container per model (homelab/folivox:fork,
# studio.slice, --memory 16g, removed after), in the order q8_0, q6_k, q4_k, q8_0 so each quantized run sits between
# two q8_0 runs. Each: Whisper int8 loaded first as in the studio, the server's cold load, a warm-up, 3 timed repeats
# of the 300-character passage, then fragments 1-6 with QA; NVML reads in-process. Each container has a hard limit
# (timeout -k 10 125) so the four end inside the locks' turn.
#   BIG_SCRATCH=<session scratch> am5_turn.sh OUT     (FOLIVOX_WT: the folivox worktrees, default $HOME/dev/folivox-wt)
set -uo pipefail
S=${BIG_SCRATCH:?set BIG_SCRATCH to the session scratch (commit-gate.sh, perf-gpu.lock, model-weights/)}
WT=${FOLIVOX_WT:-$HOME/dev/folivox-wt}
here=$(cd "$(dirname "$0")" && pwd)
OUT=$1; mkdir -p "$OUT"/{home,cache,config,tmp}
if [ "${LOCKED:-}" != 1 ]; then
  n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
  [ "$n" = 0 ] || { echo "dmesg unhealthy ($n)"; exit 98; }
  exec flock -w 7200 "$HOME/.local/state/homelab/am5-gpu.lock" flock -w 7200 "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" \
    flock -w 7200 "$S/perf-gpu.lock" "$S/commit-gate.sh" env LOCKED=1 "$0" "$@"
fi
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "dmesg unhealthy ($n) inside locks"; exit 98; }
if docker top narrate-folivox-1 -eo pid,args 2>/dev/null | grep -q audiocpp_server; then echo "DEFER studio busy"; exit 96; fi
echo "LOCKED $(date -u +%T)"
i=0
for m in fish-s2 fish-s2-q6k fish-s2-q4k fish-s2; do
  i=$((i + 1)); name=s2-quant-$$-$i
  docker run --rm --ulimit core=0 --name "$name" --cgroup-parent=studio.slice --memory 16g --gpus all -u 1000:1000 --network none \
    -v "$S/model-weights:/mw:ro" -v "$S/model-weights/s2pro-quant:/mq:ro" -v "$OUT:/out" \
    -v "$WT/perf/tools/perf/runs/model-trials:/trials:ro" -v "$here:/s:ro" \
    -v "$WT/xall/src:/xall/src:ro" \
    -v "$WT/perf/docs/perf/2026-12-02-model-trials/inputs:/inputs:ro" \
    -e PYTHONPATH=/xall/src -e HF_HUB_OFFLINE=1 -e NVIDIA_DRIVER_CAPABILITIES=compute,utility \
    -e HOME=/out/home -e XDG_CACHE_HOME=/out/cache -e XDG_CONFIG_HOME=/out/config -e TMPDIR=/out/tmp \
    -e FOLIVOX_NATIVE_THREADS=12 --entrypoint timeout homelab/folivox:fork -k 10 125 \
    /opt/folivox/bin/python /s/trial_quant.py --model "$m" --voice en-peter-yearsley --start 1 --end 7 --speed 3 \
    --budget 1e9 --out "/out/$i-$m" 2>&1 | grep -E '^(TURN|\{)' | cut -c1-400
  echo "END $i $m rc=${PIPESTATUS[0]} $(date -u +%T)"
  docker rm -f "$name" >/dev/null 2>&1
done
echo "DONE $(date -u +%T)"
