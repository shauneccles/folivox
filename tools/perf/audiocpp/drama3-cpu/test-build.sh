#!/usr/bin/env bash
# test-build.sh SRC BUILD TARGET... : CPU-only build of unit-test targets in the build image, then runs each from SRC. Run through the
# commit gate; 12 GB, two jobs. Needs nothing from the model weights.
set -euo pipefail
src=$1 build=$2; shift 2
docker run --rm --ulimit core=0 --cpus 2 --memory 12g -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$src:/src:ro" -v "$build:/build" -w /build local/audiocpp-build:12.8-2404 nice -n 10 bash -c '
    set -e
    [ -f build.ninja ] || cmake -S /src -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release -DENGINE_ENABLE_CUDA=OFF -DENGINE_ENABLE_VULKAN=OFF \
      -DENGINE_BUILD_TESTS=ON -DENGINE_ENABLE_NATIVE_CPU=OFF -DAUDIOCPP_MODEL_SET=custom "-DAUDIOCPP_MODELS=fish_drama3"
    cmake --build /build --parallel 2 --target "$@"
    for t in "$@"; do echo "== $t"; (cd /src && timeout 600 /build/bin/$t) ; echo "exit $?"; done
  ' _ "$@"
