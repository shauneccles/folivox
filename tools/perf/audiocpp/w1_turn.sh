#!/usr/bin/env bash
# One wave-1 GPU turn: the commit gate, then the three GPU locks (gpu_turn.sh), then a fresh container (removed at the
# end) whose command runs under timeout -k 10 540 inside it, so the GPU work ends before the locks drop.
# Weights from model-weights/ only (no studio volume). Usage: tools/perf/audiocpp/w1_turn.sh NAME <python args...>
# W1_INNER=1: only the container (the caller already holds the gate and the locks, as w1_pairs.py does).
#   e.g. tools/perf/audiocpp/w1_turn.sh codes /perf/audiocpp/d3_codes_probe.py --out /sb/results/w1-codes base reuse:fish_drama3.reuse_prefill=true
set -u
name=$1; shift
B=${BIG_SCRATCH:?}
MW=$B/model-weights
HERE=$(cd "$(dirname "$0")" && pwd)
wrap=("$B/commit-gate.sh" "$HERE/gpu_turn.sh")
[ "${W1_INNER:-0}" = 1 ] && wrap=()
exec "${wrap[@]}" docker run --rm --name "w1-$name" --memory 24g --ulimit core=0 --cgroup-parent=studio.slice \
  --cpu-shares 8192 --gpus all --network none --user 1000:1000 \
  -v "$B/perf-sandbox:/sb" -v "$HERE:/perf:ro" \
  -v "$MW/fish-drama3:/data/share/folivox/engines/drama3-native-q3/weights:ro" \
  -v "$MW/whisper-large-v3-turbo:/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/local:ro" \
  -v "$MW/voice-b:/voice:ro" -e BENCH_VOICE_DIR=/voice \
  -e FOLIVOX_NATIVE_THREADS=12 -e HF_HUB_OFFLINE=1 -e TMPDIR=/sb/tmp -e XDG_CACHE_HOME=/sb/cache \
  -e XDG_CONFIG_HOME=/sb/config -e NVIDIA_DRIVER_CAPABILITIES=compute,utility \
  --entrypoint timeout homelab/folivox:fork -k 10 540 /opt/folivox/bin/python -u "$@"
