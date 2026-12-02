#!/usr/bin/env bash
# Builds fa_kv_bench against the ggml static libs of an existing audio.cpp CUDA build dir and runs it on the GPU.
# Usage: build_and_run.sh AUDIOCPP_SRC AUDIOCPP_BUILD_DIR   (e.g. .../audio.cpp-main  .../build/c-s2); run under the three GPU locks.
set -euo pipefail
src=$(realpath "$1") build=$(realpath "$2"); here=$(cd "$(dirname "$0")" && pwd)
docker run --rm --gpus all --cpus 2 -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$src:/src:ro" -v "$build:/build:ro" -v "$here:/bench" -w /tmp \
  local/audiocpp-build:12.8-2404 bash -c '
  set -e
  g++ -O2 -std=c++17 -I/src/external/ggml/include /bench/fa_kv_bench.cpp -o /tmp/fa_kv_bench \
    /build/ggml/src/ggml-cuda/libggml-cuda.a /build/ggml/src/libggml.a /build/ggml/src/libggml-cpu.a /build/ggml/src/libggml-base.a \
    -L/usr/local/cuda/lib64 -L/usr/local/cuda/lib64/stubs -lcudart -lcublas -lcublasLt -lcuda -lnccl -lgomp -lpthread -ldl
  /tmp/fa_kv_bench'
