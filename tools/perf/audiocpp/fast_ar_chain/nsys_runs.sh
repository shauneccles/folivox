#!/usr/bin/env bash
# Usage: commit-gate.sh flock (the three GPU locks) tools/perf/audiocpp/fast_ar_chain/nsys_runs.sh OUT_DIR NAME:SRC:BUILD_DIR...
# One parity-probe run (README sentence, seed 7, CUDA) per build under Nsight Systems (CUDA trace with graph nodes,
# sqlite export to OUT_DIR/NAME-nsys.sqlite, codes to OUT_DIR/NAME/), in the CUDA 12.8 build image with SRC as the
# working directory (assets, model_specs). Needs FAC_ROOT (weights at $FAC_ROOT/model-weights/s2pro-q8, nsys under
# $FAC_ROOT/ncu-native). Each run is capped at 540 s inside its container. Checks dmesg and hs-decide first.
set -u
out=$1; shift
mkdir -p "$out"
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
if [ "$n" != 0 ]; then echo "GPU-HEALTH-FAIL dmesg=$n" >> "$out/nsys.log"; exit 98; fi
if docker ps --format '{{.Names}}' | grep -q hs-decide; then echo "GUARD-FAIL hs-decide container up" >> "$out/nsys.log"; exit 97; fi
for spec in "$@"; do
  IFS=: read -r name src build <<< "$spec"
  echo "RUN $name $(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)" >> "$out/nsys.log"
  docker run --rm --ulimit core=0 --memory 16g --gpus all --cgroup-parent=studio.slice --entrypoint "" -u "$(id -u):$(id -g)" \
    -e HOME=/tmp -e TMPDIR=/tmp -v "$src:/src:ro" -v "$build:/build:ro" -v "$FAC_ROOT/model-weights/s2pro-q8:/models:ro" \
    -v "$out:/out" -v "$FAC_ROOT/ncu-native:/nsysroot:ro" -w /src local/audiocpp-build:12.8-2404 \
    timeout -k 10 540 /nsysroot/s/opt/nvidia/nsight-systems/2026.5.2/target-linux-x64/nsys profile -t cuda,osrt \
      --cuda-graph-trace=node -f true --export sqlite -o "/out/$name-nsys" \
    /build/bin/fish_codes_parity_probe --model /models/fish-audio-s2-pro-q8_0.gguf --voice-ref assets/resources/b.wav \
      --reference-text "Some call me nature. Others call me Mother Nature." \
      --text "The final render is ready for review. It took most of the night, but every chapter is in." \
      --seed 7 --backend cuda --threads 8 --out "/out/$name" >> "$out/nsys.log" 2>&1
  echo "done $name rc=$? $(date -u +%T)" >> "$out/nsys.log"
done
