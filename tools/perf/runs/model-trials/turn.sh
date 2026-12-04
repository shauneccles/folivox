#!/usr/bin/env bash
# Model trials 2026-12-02 (in audio.cpp): one GPU turn, run by run.sh inside the three locks and then the commit gate.
#   turn.sh MODEL VOICE START END SPEED [BUDGET]
# Guards (tools/perf/audiocpp/audiocpp_gpu_guard.sh): dmesg GPU-health count 0, no hs-decide container, the card nearly idle
# (one nvidia-smi query); plus no audiocpp_server in the live studio. Then trial.py in a fresh container (studio.slice,
# --memory 16g, removed when it ends) under timeout -k 10 540 inside the container, so the GPU process always ends
# before the locks drop. Windows' GPU memory counters are sampled around it (win_wrap.py).
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
: "${SCRATCH_ROOT:?set SCRATCH_ROOT to the session scratch folder}"
MT=${MT:-$SCRATCH_ROOT/model-trials}
MW=${MW:-$SCRATCH_ROOT/model-weights}
XALL=${XALL:-$HOME/dev/folivox-wt/xall}   # a checkout of Folivox xall c742149
RUNS=${RUNS:-$MT/runs-audiocpp}; mkdir -p "$RUNS"/{home,cache,config,tmp}; LOG=$RUNS/turns.log
model=$1 voice=$2 start=$3 end=$4 speed=$5 budget=${6:-330}
PAIR_MAX_MIB=${PAIR_MAX_MIB:-3200} PAIR_MAX_W=${PAIR_MAX_W:-120}
. "$here/../audiocpp_gpu_guard.sh"
if docker top narrate-folivox-1 -eo pid,args 2>/dev/null | grep -q audiocpp_server; then
  echo "DEFER-STUDIO $(date -u +%T)" >> "$LOG"; exit 96
fi
name=model-trials-a-$$
echo "TURN $model $voice $start-$end speed=$speed $(date -u +%T)" >> "$LOG"
python3 "$here/win_wrap.py" "$RUNS/win.jsonl" "$model/$voice/$start-$end" -- \
  docker run --rm --name "$name" --cgroup-parent=studio.slice --memory 16g --ulimit core=0 --gpus all -u 1000:1000 \
    -v "$MW:/mw:ro" -v "$MT:/mt:ro" -v "$RUNS:/out" -v "$here:/trials:ro" \
    -v "$XALL/src:/xall/src:ro" \
    -v "$(cd "$here/../../../../docs/perf/2026-12-02-model-trials/inputs" && pwd -P):/inputs:ro" \
    -e PYTHONPATH=/xall/src -e HF_HUB_OFFLINE=1 -e NVIDIA_DRIVER_CAPABILITIES=compute,utility \
    -e HOME=/out/home -e XDG_CACHE_HOME=/out/cache -e XDG_CONFIG_HOME=/out/config -e TMPDIR=/out/tmp \
    -e FOLIVOX_NATIVE_THREADS=12 --entrypoint timeout homelab/folivox:fork -k 10 540 \
    /opt/folivox/bin/python /trials/trial.py --model "$model" --voice "$voice" \
    --start "$start" --end "$end" --speed "$speed" --budget "$budget" --out "/out/$model/$voice" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
docker rm -f "$name" >/dev/null 2>&1
echo "END $model $voice rc=$rc $(date -u +%T)" >> "$LOG"
exit "$rc"
