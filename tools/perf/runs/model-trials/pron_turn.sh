#!/usr/bin/env bash
# Deeper trial 2026-12-03: the pronunciation probe (pron_probe.py) for one model, as one am5 GPU turn. Run it through
# run_any.sh (dmesg check, the three GPU locks in order, then the commit gate). Same guards and container as turn.sh:
# studio.slice, --memory 16g, --ulimit core=0, removed when it ends, timeout -k 10 540 inside. The phoneme model is the
# studio's own copy (narrate-data's Hugging Face cache, mounted read-only).
#   pron_turn.sh MODEL
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
: "${SCRATCH_ROOT:?set SCRATCH_ROOT to the session scratch folder}"
MT=${MT:-$SCRATCH_ROOT/model-trials}
MW=${MW:-$SCRATCH_ROOT/model-weights}
XALL=${XALL:-$HOME/dev/folivox-wt/xall}
HF=${HF:-/var/lib/docker/volumes/narrate-data/_data/cache/huggingface/hub/models--facebook--wav2vec2-xlsr-53-espeak-cv-ft}
RUNS=${RUNS:-$MT/runs-deeper}; mkdir -p "$RUNS"/{home,cache,config,tmp}; LOG=$RUNS/turns.log
model=$1
PAIR_MAX_MIB=${PAIR_MAX_MIB:-3200} PAIR_MAX_W=${PAIR_MAX_W:-120}
. "$here/../audiocpp_gpu_guard.sh"
if docker top narrate-folivox-1 -eo pid,args 2>/dev/null | grep -q audiocpp_server; then
  echo "DEFER-STUDIO $(date -u +%T)" >> "$LOG"; exit 96
fi
REV=2c733782da5604684829819a5eb744c193fe9398  # folivox.qa.phonemes.REVISION
echo "PRON $model $(date -u +%T)" >> "$LOG"
docker run --rm --name "pron-probe-$$" --cgroup-parent=studio.slice --memory 16g --ulimit core=0 --gpus all -u 1000:1000 \
  -v "$MW:/mw:ro" -v "$MT:/mt:ro" -v "$RUNS:/out" -v "$here:/trials:ro" -v "$XALL/src:/xall/src:ro" -v "$HF:/hf:ro" \
  -e PYTHONPATH=/xall/src -e HF_HUB_OFFLINE=1 -e NVIDIA_DRIVER_CAPABILITIES=compute,utility \
  -e HOME=/out/home -e XDG_CACHE_HOME=/out/cache -e XDG_CONFIG_HOME=/out/config -e TMPDIR=/out/tmp \
  -e FOLIVOX_NATIVE_THREADS=12 --entrypoint timeout homelab/folivox:fork -k 10 540 \
  /opt/folivox/bin/python /trials/pron_probe.py --model "$model" --cv3 /trials/pron/probe-cosyvoice3.json \
  --fish /trials/pron/probe2-fish-s2.json --phoneme-model "/hf/snapshots/$REV" --out "/out/pron-$model.json" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
echo "END pron $model rc=$rc $(date -u +%T)" >> "$LOG"
exit "$rc"
