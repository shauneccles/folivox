#!/usr/bin/env bash
# s2w2-build.sh: build the parity probe and audiocpp_cli for upstream main and the two rebased branches in one build dir
set -euo pipefail
A=$BIG_SCRATCH/audiocpp-src/audio.cpp; TW=$BIG_SCRATCH/audiocpp-src/w2a-upmain; BD=$BIG_SCRATCH/audiocpp-src/build/s2-wave2
cd $TW
for v in main pack disk; do
  case $v in main) ref=516f437c;; pack) ref=fish-s2-packed-weights-on-main;; disk) ref=fish-s2-reference-disk-cache-on-main;; esac
  git checkout -q --detach $ref
  docker run --rm --cpus 2 --memory 12g --ulimit core=0 -u "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$TW:/src:ro" -v "$BD:/build" -w /build local/audiocpp-build:12.8-2404 bash -c '
      set -e
      [ -f build.ninja ] || echo "no build.ninja" >&2
      cmake --build /build --parallel 2 --target fish_codes_parity_probe audiocpp_cli' 2>&1 | grep -E 'error|FAILED|Linking' || true
  cp $BD/bin/fish_codes_parity_probe $BD/bin/$v-probe
  cp $BD/bin/audiocpp_cli $BD/bin/$v-cli
  echo built $v
done
git checkout -q --detach 516f437c
