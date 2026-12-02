#!/usr/bin/env bash
# Usage: scripts/perf/audiocpp/audiocpp_sandbox.sh SB_DIR   (creates the audiocpp-sandbox container if it does not exist)
# The perf hunt's bench container (2026-12-01): the Folivox fork image with the GPU, narrate-data read-only (models
# and the release's CUDA libraries), SB_DIR as /sb (bin/, results/, shim/, tmp/) and scripts/perf as /perf
# (bench_native.py at /perf/bench, s2_token_check.py at /perf/audiocpp). It only
# sleeps; bench_native.py, s2_token_check.py and the CLI repro run in it with docker exec -u 1000:1000.
set -euo pipefail
sb=$(realpath "$1"); here=$(cd "$(dirname "$0")" && pwd); perf=$(cd "$here/.." && pwd)
mkdir -p "$sb/tmp" "$sb/config" "$sb/cache" "$sb/results" "$sb/shim"
[ -e "$sb/shim/nvidia-smi" ] || cp "$perf/gpu/nvidia-smi-shim.sh" "$sb/shim/nvidia-smi"
docker ps -a --format '{{.Names}}' | grep -qx audiocpp-sandbox && { echo "audiocpp-sandbox exists"; exit 0; }
docker run -d --name audiocpp-sandbox --gpus all --memory 32g --entrypoint sleep -u 0 -v narrate-data:/data:ro -v "$sb:/sb" \
  -v "$perf:/perf:ro" -e NVSMI_LOG=/sb/results/nvsmi-calls.log -e XDG_CONFIG_HOME=/sb/config -e HF_HUB_OFFLINE=1 -e FOLIVOX_NATIVE_THREADS=16 \
  -e NVIDIA_DRIVER_CAPABILITIES=compute,utility -e TMPDIR=/sb/tmp -e XDG_CACHE_HOME=/sb/cache homelab/folivox:fork infinity
