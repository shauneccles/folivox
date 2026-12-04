#!/usr/bin/env bash
set -euo pipefail
# setup-wt.sh NAME [BRANCH]: worktree of fish-integration (d8e21ffc) with the parity probe overlaid uncommitted and old mtimes
A=$BIG_SCRATCH/audiocpp-src/audio.cpp
name=$1; branch=${2:-}
W=$BIG_SCRATCH/audiocpp-src/w2a-$name
if [ -n "$branch" ]; then git -C $A worktree add -b "$branch" "$W" d8e21ffc; else git -C $A worktree add --detach "$W" d8e21ffc; fi
git -C $A diff 86f338d6 fork/fish-audio-parity-probe | git -C "$W" apply
find "$W" -type f -not -path '*/.git' -not -path '*/.git/*' -exec touch -d '2026-12-01 00:00' {} +
# the 1491 build was of ar.cpp from 1491 and an older probe; refresh what differs
touch "$W/src/models/fish_audio/ar.cpp" "$W/tests/fish_audio/fish_codes_parity_probe.cpp" "$W/cmake/tests/models.cmake"
echo "$W"
