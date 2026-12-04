#!/usr/bin/env bash
# w2b-gpu.sh 'CMD' : one GPU turn: commit gate, dmesg check, the three locks, a 16 GB container, a hard 540 s limit inside.
# CMD runs in the container: /bin1 = w2b-bin (build outputs), /w = model weights (ro), /out = probe-out/w2b, /assets = repo assets (ro),
# /nsys = Nsight Systems (ro).
set -u
A=$BIG_SCRATCH/audiocpp-src
S=$BIG_SCRATCH
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "dmesg unhealthy ($n), not running"; exit 3; }
exec $BIG_SCRATCH/commit-gate.sh flock -w 7200 $HOME/.local/state/homelab/am5-gpu.lock flock -w 7200 $HOME/.cache/homelab-tests/hs-decide-gpu.lock \
  flock -w 7200 $S/perf-gpu.lock \
  docker run --rm --ulimit core=0 --name w2b-gpu --gpus all --memory ${MEM:-16g} --entrypoint "" -u 1000:1000 -e HOME=/tmp -e TMPDIR=/tmp \
    -v $A/w2b-bin:/bin1:ro -v $S/model-weights:/w:ro -v $A/probe-out/w2b:/out -v $A/parity-probe-src/assets:/assets:ro \
    -v $S/ncu-native:/nsysroot:ro -w /out local/audiocpp-build:12.8-2404 timeout -k 10 540 bash -c "$1"
