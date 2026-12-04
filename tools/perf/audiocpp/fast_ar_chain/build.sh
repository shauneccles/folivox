#!/usr/bin/env bash
# Usage: commit-gate.sh slots.sh -n 2 -- tools/perf/audiocpp/fast_ar_chain/build.sh SRC BUILD_DIR
# Builds the Fish parity probe and audiocpp_server from audio.cpp SRC (a checkout with the #1501 probe merged) for
# the fast-AR chain checks (2026-12-02): CUDA sm_86 only, fish_audio only, release flags otherwise, in the CUDA 12.8
# build image, nice'd, at most FF_SLOTS (2) jobs in 12 GB (the owner's memory-commit limits). Reuses BUILD_DIR if it exists.
set -euo pipefail
src=$(realpath "$1"); mkdir -p "$2"; build=$(realpath "$2"); jobs=${FF_SLOTS:-2}
docker run --rm --ulimit core=0 --cpus "$jobs" --memory 12g -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$src:/src:ro" -v "$build:/build" \
  -w /build local/audiocpp-build:12.8-2404 bash -c '
    set -e
    [ -f build.ninja ] || cmake -S /src -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_EXE_LINKER_FLAGS="-static-libstdc++ -static-libgcc" -DENGINE_ENABLE_CUDA=ON -DENGINE_ENABLE_VULKAN=OFF \
      -DENGINE_ENABLE_CUDA_GRAPHS=ON -DENGINE_ENABLE_LLAMAFILE=ON -DENGINE_ENABLE_NATIVE_CPU=OFF \
      -DCMAKE_CUDA_ARCHITECTURES=86 -DAUDIOCPP_MODEL_SET=custom -DAUDIOCPP_MODELS=fish_audio \
      -DENGINE_BUILD_TESTS=OFF -DENGINE_BUILD_MODEL_TESTS=ON
    nice -n 10 cmake --build /build --parallel '"$jobs"' --target fish_codes_parity_probe audiocpp_server
  '
ls -la "$build/bin/fish_codes_parity_probe" "$build/bin/audiocpp_server"
