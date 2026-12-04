#!/usr/bin/env bash
# Usage: [LAYERS=31] [IDLE_MIB=1000] FOLIVOX_JOBS_HEADER=<curl header file> tools/perf/bench/phase1_rest.sh   (remaining Phase 1 runs, in order)
# The order used on 2026-12-01 after the pause: audio.cpp main+patches pairs (m; Drama 3 first), Whisper int8 (d), the S2 graph-opt
# repeat (c), Drama 3 threads/cuda_perf/graph switches at 30 layers (a2). Each step skips finished variants; the chain
# stops on a failed GPU health check (rc 2) or a hung server (rc 4). Every GPU turn takes the three locks (phase1.py).
set -u
cd "$(dirname "$0")/../../.."
: "${FOLIVOX_JOBS_HEADER:?set FOLIVOX_JOBS_HEADER to the studio jobs API header file}"
IDLE=(--idle-gpu --idle-mib "${IDLE_MIB:-1000}")  # IDLE_MIB: what the desktop alone holds may exceed 1000 MiB
run() { echo "=== $* $(date -u +%T)"; python3 -u tools/perf/bench/phase1.py "$@"; rc=$?; echo "rc=$rc"; [ $rc = 2 ] && exit 2; [ $rc = 4 ] && exit 4; return 0; }
L=${LAYERS:-31}  # Drama 3 CPU expert layers: 31 is what the shipped sizing (homelab #1107) gives with Whisper counted
run exp m --layers "$L" --only "m-v4-d3-l$L" --only "m-d3-l$L" "${IDLE[@]}"   # the Drama 3 pairs first
run exp m --layers "$L" "${IDLE[@]}"
run exp d "${IDLE[@]}"
run exp c --only s2-graphopt-b "${IDLE[@]}"
run exp a2 --layers "$L" "${IDLE[@]}"
echo CHAIN-DONE
