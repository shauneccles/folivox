#!/usr/bin/env bash
# Usage: slots.sh -n 6 -- tools/perf/audiocpp/audiocpp_fish_scope_check.sh SRC BUILD_ROOT
# Build-scope check for the Fish fast-AR sampler (2026-12-02, upstream PR #1491 review): configures audio.cpp SRC
# for CUDA (sm_86 only) twice in the audiocpp build image, once without fish_audio (AUDIOCPP_MODEL_SET=core) and
# once with only fish_audio, and reports whether cuda_fast_sampler.cu is in each build graph. The build without
# fish_audio is then built and linked (audiocpp_server and audiocpp_cli) and its binaries are checked for sampler
# symbols. Prints SCOPE-OK when the sampler appears only with fish_audio and the fish-less build links.
set -euo pipefail
src=$(realpath "$1"); root=$2; jobs=${FF_SLOTS:-6}
mkdir -p "$root/nofish" "$root/fishonly"; root=$(realpath "$root")
run() { docker run --rm --cpus "$jobs" --memory 24g -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$src:/src:ro" -v "$root:/b" \
  local/audiocpp-build:12.8-2404 "$@"; }
common=(-G Ninja -DCMAKE_BUILD_TYPE=Release -DENGINE_ENABLE_CUDA=ON -DENGINE_ENABLE_VULKAN=OFF -DENGINE_BUILD_TESTS=OFF
  -DCMAKE_CUDA_ARCHITECTURES=86 -DENGINE_ENABLE_NATIVE_CPU=OFF -DENGINE_ENABLE_CUDA_GRAPHS=ON)
run cmake -S /src -B /b/nofish "${common[@]}" -DAUDIOCPP_MODEL_SET=core > "$root/nofish.configure.log" 2>&1
run cmake -S /src -B /b/fishonly "${common[@]}" -DAUDIOCPP_MODEL_SET=custom -DAUDIOCPP_MODELS=fish_audio > "$root/fishonly.configure.log" 2>&1
grep -h 'model composite' "$root/nofish.configure.log" "$root/fishonly.configure.log"
n_no=$(grep -c 'fast_sampler.cu' "$root/nofish/build.ninja" || true)
n_fish=$(grep -c 'fast_sampler.cu' "$root/fishonly/build.ninja" || true)
echo "fast_sampler.cu rules: without fish_audio $n_no, with fish_audio $n_fish"
run cmake --build /b/nofish --parallel "$jobs" --target audiocpp_server audiocpp_cli > "$root/nofish.build.log" 2>&1 && echo "nofish build+link: OK" || { echo "nofish build+link: FAILED"; tail -20 "$root/nofish.build.log"; exit 1; }
syms=$(nm -C "$root/nofish/bin/audiocpp_server" "$root/nofish/bin/audiocpp_cli" 2>/dev/null | grep -c hip_fast_sampler || true)
echo "sampler symbols in the fish-less binaries: $syms"
[ "$n_no" = 0 ] && [ "$n_fish" -gt 0 ] && [ "$syms" = 0 ] && echo SCOPE-OK || echo SCOPE-FAIL
