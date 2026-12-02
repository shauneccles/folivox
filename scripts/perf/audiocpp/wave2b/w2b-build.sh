#!/usr/bin/env bash
# w2b-build.sh REF NAME : checkout REF in the shared w2b-build worktree, build probe+cli in the shared build dir, copy bins to w2b-bin/NAME
set -euo pipefail
ref=$1 name=$2
A=$BIG_SCRATCH/audiocpp-src
git -C $A/w2b-build checkout -q --detach "$ref"
jobs=${FF_SLOTS:-6}
docker run --rm --ulimit core=0 --cpus "$jobs" --memory 12g -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$A/w2b-build:/src:ro" -v "$A/build/w2b:/build" -w /build local/audiocpp-build:12.8-2404 nice -n 10 bash -c '
    set -e
    [ -f build.ninja ] || cmake -S /src -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release \
      "-DCMAKE_EXE_LINKER_FLAGS=-static-libstdc++ -static-libgcc" \
      -DENGINE_ENABLE_CUDA=ON -DENGINE_ENABLE_VULKAN=OFF -DENGINE_BUILD_TESTS=OFF \
      -DAUDIOCPP_VERSION=0.9.7 -DAUDIOCPP_DEPLOYMENT_BUILD=ON -DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=ON \
      -DAUDIOCPP_USE_SYSTEM_OPENSSL=ON -DENGINE_ENABLE_LLAMAFILE=ON -DENGINE_ENABLE_CUDA_GRAPHS=ON \
      "-DCMAKE_CUDA_ARCHITECTURES=86" -DENGINE_ENABLE_NATIVE_CPU=OFF \
      -DAUDIOCPP_MODEL_SET=custom "-DAUDIOCPP_MODELS=fish_audio;fish_drama3" -DENGINE_BUILD_MODEL_TESTS=ON
    cmake --build /build --parallel '"$jobs"' --target audiocpp_cli fish_codes_parity_probe
  '
mkdir -p $A/w2b-bin/$name
cp $A/build/w2b/bin/audiocpp_cli $A/build/w2b/bin/fish_codes_parity_probe $A/w2b-bin/$name/
sha256sum $A/w2b-bin/$name/*
echo BUILD_OK $name
