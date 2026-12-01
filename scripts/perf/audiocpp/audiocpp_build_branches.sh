#!/usr/bin/env bash
# Usage: slots.sh -n 6 -- scripts/perf/audiocpp/audiocpp_build_branches.sh SRC BUILD_DIR OUT_ROOT [--cli] NAME:REF...
# Builds audiocpp_server (and audiocpp_cli with --cli) for each git REF of the audio.cpp checkout SRC, one after
# another in one incremental BUILD_DIR, with the release recipe (build_audiocpp.sh release); binaries land in
# OUT_ROOT/NAME. Leaves SRC detached at its last REF. (2026-12-01, upstream PR branch checks.)
set -euo pipefail
src=$1 build=$2 out=$3; shift 3
cli=0; if [ "${1:-}" = --cli ]; then cli=1; shift; fi
here=$(cd "$(dirname "$0")" && pwd); jobs=${FF_SLOTS:-6}
for pair in "$@"; do
  name=${pair%%:*} ref=${pair#*:}
  git -C "$src" checkout -q --detach "$ref"
  AUDIOCPP_VERSION=${AUDIOCPP_VERSION:-0.9.7} "$here/build_audiocpp.sh" release "$src" "$build" "$out/$name" "$jobs"
  if [ $cli = 1 ]; then
    docker run --rm --cpus "$jobs" --memory 24g -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$(realpath "$src"):/src:ro" \
      -v "$(realpath "$build"):/build" -w /build local/audiocpp-build:12.8-2404 cmake --build /build --parallel "$jobs" --target audiocpp_cli
    cp "$build/bin/audiocpp_cli" "$out/$name/"; sha256sum "$out/$name/audiocpp_cli"
  fi
done
