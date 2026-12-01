#!/usr/bin/env bash
# Usage: FOLIVOX_JOBS_HEADER=<curl header file> scripts/perf/bench/phase1_rest.sh   (runs the remaining Phase 1 experiments in order)
# The order used on 2026-12-01 after the pause: audio.cpp main+patches pairs (m), Whisper int8 (d), the S2 graph-opt
# repeat (c), Drama 3 threads/cuda_perf/graph switches at 30 layers (a2). Each step skips finished variants; the chain
# stops on a failed GPU health check (rc 2) or a hung server (rc 4). Every GPU turn takes the three locks (phase1.py).
set -u
cd "$(dirname "$0")/../../.."
: "${FOLIVOX_JOBS_HEADER:?set FOLIVOX_JOBS_HEADER to the studio jobs API header file}"
run() { echo "=== $* $(date -u +%T)"; python3 -u scripts/perf/bench/phase1.py "$@"; rc=$?; echo "rc=$rc"; [ $rc = 2 ] && exit 2; [ $rc = 4 ] && exit 4; return 0; }
run exp m --layers 30 --idle-gpu
run exp d --idle-gpu
run exp c --only s2-graphopt-b --idle-gpu
run exp a2 --layers 30 --idle-gpu
echo CHAIN-DONE
