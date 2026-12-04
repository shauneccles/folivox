#!/usr/bin/env bash
# Build audiocpp_server from an audio.cpp checkout in a CUDA 12.8 build container (perf hunt, 2026-12-01).
#
#   tools/perf/audiocpp/build_audiocpp.sh VARIANT SRC_DIR BUILD_DIR OUT_DIR [JOBS]
#
# VARIANT
#   release  the v0.9.4 release's Linux CUDA server build (release.yml, job linux-cuda-colab): CUDA archs
#            75;80;86;89;90, ENGINE_ENABLE_NATIVE_CPU=OFF (ggml's generic x86: AVX, AVX2, BMI2, FMA, F16C),
#            llamafile and CUDA graphs on, static libstdc++/libgcc, system OpenSSL, native model manager.
#   tuned    the same, but CMAKE_CUDA_ARCHITECTURES=86 only and the ggml CPU backend built for Zen 4/5:
#            GGML_AVX512, _VBMI, _VNNI, _BF16 and AVX-VNNI on top of the generic set. Explicit flags rather than
#            GGML_NATIVE, so the result does not depend on the build host.
#
# SRC_DIR may be any audio.cpp tree: the Fish S2 patches (docs/perf/2026-12-01/audiocpp/*.patch, git am onto v0.9.4)
# build with either variant; the recommended ship build is "release" on the patched tree.
#
# Run it through the machine-load gate: slots.sh -- tools/perf/audiocpp/build_audiocpp.sh ...  (JOBS defaults to $FF_SLOTS,
# and the container gets --cpus JOBS, since docker's children escape the gate's scope).
# The server binary lands in OUT_DIR together with the CUDA libraries it needs (copied from LIBS_FROM when set).
set -euo pipefail
variant=$1 src=$(realpath "$2") build=$3 out=$4 jobs=${5:-${FF_SLOTS:-4}}
here=$(cd "$(dirname "$0")" && pwd)
image=local/audiocpp-build:12.8-2404
docker image inspect "$image" >/dev/null 2>&1 || docker build -t "$image" -f "$here/audiocpp-build.Dockerfile" "$here"
mkdir -p "$build" "$out"
build=$(realpath "$build")

common=(-G Ninja -DCMAKE_BUILD_TYPE=Release
  -DCMAKE_EXE_LINKER_FLAGS='-static-libstdc++ -static-libgcc'
  -DENGINE_ENABLE_CUDA=ON -DENGINE_ENABLE_VULKAN=OFF -DENGINE_BUILD_TESTS=OFF
  -DAUDIOCPP_VERSION=${AUDIOCPP_VERSION:-0.9.4} -DAUDIOCPP_DEPLOYMENT_BUILD=ON -DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=ON
  -DAUDIOCPP_USE_SYSTEM_OPENSSL=ON -DENGINE_ENABLE_LLAMAFILE=ON -DENGINE_ENABLE_CUDA_GRAPHS=ON)
case $variant in
  release) extra=("-DCMAKE_CUDA_ARCHITECTURES=75;80;86;89;90" -DENGINE_ENABLE_NATIVE_CPU=OFF) ;;
  tuned)   extra=(-DCMAKE_CUDA_ARCHITECTURES=86 -DENGINE_ENABLE_NATIVE_CPU=OFF
                  -DGGML_AVX512=ON -DGGML_AVX512_VBMI=ON -DGGML_AVX512_VNNI=ON -DGGML_AVX512_BF16=ON
                  -DGGML_AVX_VNNI=ON) ;;
  *) echo "unknown variant $variant" >&2; exit 2 ;;
esac

docker run --rm --cpus "$jobs" --memory 24g -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$src:/src:ro" -v "$build:/build" -w /build "$image" bash -c '
    set -e
    [ -f build.ninja ] || cmake -S /src -B /build "$@"
    cmake --build /build --parallel '"$jobs"' --target audiocpp_server
  ' _ "${common[@]}" "${extra[@]}"

cp "$build/bin/audiocpp_server" "$out/"
if [ -n "${LIBS_FROM:-}" ]; then cp -n "$LIBS_FROM"/lib*.so* "$out/"; fi
cp -rn "$src/model_specs" "$out/" 2>/dev/null || true
sha256sum "$out/audiocpp_server"
