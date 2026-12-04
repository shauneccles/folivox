#!/usr/bin/env bash
# build.sh REF NAME : check REF out in the shared build worktree, build the server and CLI with the studio's recipe (CUDA arch 86,
# fish_audio and fish_drama3 only, one shared incremental build dir), and put them with the CUDA libraries and model specs in
# $W3_BIN/NAME. Run it through the commit gate; 12 GB, two jobs. Needs BIG_SCRATCH.
set -euo pipefail
ref=$1 name=$2
A=$BIG_SCRATCH/audiocpp-src
SRC=${W3_SRC:-$A/w2b-build}
BUILD=${W3_BUILD:-$A/build/w2b}
BIN=${W3_BIN:-$A/w3-bin}
git -C "$SRC" checkout -q --detach "$ref"
docker run --rm --ulimit core=0 --cpus 2 --memory 12g -u "$(id -u):$(id -g)" -e HOME=/tmp -e "W3_MODELS=${W3_MODELS:-fish_audio;fish_drama3}" \
  -v "$SRC:/src:ro" -v "$BUILD:/build" -w /build local/audiocpp-build:12.8-2404 nice -n 10 bash -c '
    set -e
    [ -f build.ninja ] || cmake -S /src -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release \
      "-DCMAKE_EXE_LINKER_FLAGS=-static-libstdc++ -static-libgcc" \
      -DENGINE_ENABLE_CUDA=ON -DENGINE_ENABLE_VULKAN=OFF -DENGINE_BUILD_TESTS=OFF \
      -DAUDIOCPP_VERSION=0.9.7 -DAUDIOCPP_DEPLOYMENT_BUILD=ON -DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=ON \
      -DAUDIOCPP_USE_SYSTEM_OPENSSL=ON -DENGINE_ENABLE_LLAMAFILE=ON -DENGINE_ENABLE_CUDA_GRAPHS=ON \
      "-DCMAKE_CUDA_ARCHITECTURES=86" -DENGINE_ENABLE_NATIVE_CPU=OFF \
      -DAUDIOCPP_MODEL_SET=custom "-DAUDIOCPP_MODELS=$W3_MODELS"
    cmake --build /build --parallel 2 --target audiocpp_server audiocpp_cli
  '
mkdir -p "$BIN/$name"
cp "$BUILD/bin/audiocpp_server" "$BUILD/bin/audiocpp_cli" "$BIN/$name/"
rm -rf "$BIN/$name/model_specs"; cp -r "$SRC/model_specs" "$BIN/$name/"
ls "$BIN/libcublas.so.12" >/dev/null 2>&1 || docker run --rm --entrypoint "" -v "$BIN:/out" homelab/folivox:fork bash -c 'cp /opt/audiocpp/bin/lib*.so* /out/'
cp -n "$BIN"/lib*.so* "$BIN/$name/"
sha256sum "$BIN/$name"/audiocpp_server
echo BUILD_OK "$name"
