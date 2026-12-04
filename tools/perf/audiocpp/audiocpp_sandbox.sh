#!/usr/bin/env bash
# Usage: tools/perf/audiocpp/audiocpp_sandbox.sh SB_DIR   (creates the audiocpp-sandbox container if it does not exist)
# The perf hunt's bench container (2026-12-01): the Folivox fork image with the GPU, narrate-data read-only (models
# and the release's CUDA libraries), SB_DIR as /sb (bin/, results/, shim/, tmp/) and scripts/perf as /perf. It only
# sleeps; bench_native.py, s2_token_check.py and the CLI repro run in it with docker exec -u 1000:1000.
# Since 2026-12-02 the narrate-data mount is not allowed (it holds guest data): point it at copies under
# $BIG_SCRATCH/model-weights before the next use. Remove the container (docker rm -f) when a turn ends.
set -euo pipefail
sb=$(realpath "$1"); here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$sb/tmp" "$sb/config" "$sb/cache" "$sb/results" "$sb/shim"
cp -n "$here/shim/nvidia-smi" "$sb/shim/" 2>/dev/null || true
if docker ps -a --format '{{.Names}}' | grep -qx audiocpp-sandbox; then
  docker ps --format '{{.Names}}' | grep -qx audiocpp-sandbox && { echo "audiocpp-sandbox running"; exit 0; }
  docker rm audiocpp-sandbox >/dev/null   # a stopped one (e.g. after a reboot) is recreated, not restarted
fi
# studio.slice: the host's cgroup for GPU/studio work, so the bench shares the studio's CPU and memory limits.
docker run -d --name audiocpp-sandbox --memory 16g --ulimit core=0 --cgroup-parent=studio.slice --gpus all --entrypoint sleep -u 0 -v narrate-data:/data:ro -v "$sb:/sb" \
  -v "$here:/perf:ro" -e XDG_CONFIG_HOME=/sb/config -e HF_HUB_OFFLINE=1 -e FOLIVOX_NATIVE_THREADS=16 \
  -e NVIDIA_DRIVER_CAPABILITIES=compute,utility -e TMPDIR=/sb/tmp -e XDG_CACHE_HOME=/sb/cache homelab/folivox:fork infinity
