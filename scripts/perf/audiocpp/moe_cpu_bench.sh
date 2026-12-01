#!/usr/bin/env bash
# Build moe_cpu_bench.cpp against two audio.cpp build trees' ggml CPU libraries and run both (CPU only).
#   scripts/perf/audiocpp/moe_cpu_bench.sh GGML_INCLUDE_DIR BUILD_DIR_A BUILD_DIR_B OUT_DIR [threads] [prefill_tokens] [reps]
# Run it through slots.sh with -n equal to the thread count.
set -euo pipefail
inc=$(realpath "$1") a=$(realpath "$2") b=$(realpath "$3") out=$4; shift 4
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"; out=$(realpath "$out")
for d in "$a" "$b"; do
  name=$(basename "$d")
  docker run --rm -u "$(id -u):$(id -g)" -v "$here:/s:ro" -v "$inc:/inc:ro" -v "$d:/b:ro" -v "$out:/o" \
    local/audiocpp-build:12.8-2404 g++-13 -O2 -std=c++17 -I/inc /s/moe_cpu_bench.cpp \
    /b/ggml/src/libggml-cpu.a /b/ggml/src/libggml-base.a -fopenmp -lpthread -lm -o "/o/moe_cpu_bench-$name"
done
for d in "$a" "$b" "$a" "$b"; do
  name=$(basename "$d"); echo "== $name"; "$out/moe_cpu_bench-$name" "$@"
done
