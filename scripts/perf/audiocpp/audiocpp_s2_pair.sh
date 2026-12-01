#!/usr/bin/env bash
# Usage: flock -w 7200 AM5_LOCK flock -w 7200 HSDECIDE_LOCK flock -w 7200 PERF_LOCK scripts/perf/audiocpp/audiocpp_s2_pair.sh SB_DIR LABEL_A BIN_A LABEL_B BIN_B
# Paired Fish S2 A/B (2026-12-01): two bench_native.py runs back to back in the audiocpp-sandbox container
# (scripts/perf/audiocpp/audiocpp_sandbox.sh), each with AUDIOCPP_FISH_DUMP_CODES, then s2_token_check.py (B against A).
# BIN_A/BIN_B are folder names under SB_DIR/bin holding audiocpp_server; results go to SB_DIR/results/LABEL_*,
# the log to SB_DIR/results/pair-LABEL_B.log. Guards first: dmesg GPU-health count 0, no hs-decide container on
# either Docker daemon, and one nvidia-smi query (no polling); exits 99 (defer) when the GPU already holds more
# than PAIR_MAX_MIB (1500) or draws more than PAIR_MAX_W (80) W, i.e. someone else's load (NVIDIA Broadcast, a game).
set -u
sb=$1 la=$2 ba=$3 lb=$4 bb=$5
LOG=$sb/results/pair-$lb.log
. "$(dirname "$0")/audiocpp_gpu_guard.sh"
ex=(docker exec -u 1000:1000 -e HOME=/sb/tmp -e PATH=/sb/shim:/opt/folivox/bin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin audiocpp-sandbox)
for pair in "$la:$ba" "$lb:$bb"; do
  label=${pair%%:*} bin=${pair#*:}
  mkdir -p "$sb/results/$label"; rm -f "$sb/results/$label/codes.txt"
  echo "RUN $label $(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)" >> "$LOG"
  "${ex[@]}" /opt/folivox/bin/python /perf/bench/bench_native.py --engine fish-s2 --max-fragments 6 \
    --server "/sb/bin/$bin/audiocpp_server" --env "AUDIOCPP_FISH_DUMP_CODES=/sb/results/$label/codes.txt" \
    --label "$label" --out "/sb/results/$label" >> "$LOG" 2>&1
  echo "done $label rc=$? $(date -u +%T)" >> "$LOG"
done
echo "IDENTITY" >> "$LOG"
"${ex[@]}" /opt/folivox/bin/python /perf/audiocpp/s2_token_check.py "/sb/results/$la" "/sb/results/$lb" >> "$LOG" 2>&1
echo "END $(date -u +%T) gpu(used MiB,sm,maxsm,temp,W)=$(nvidia-smi --query-gpu=memory.used,clocks.sm,clocks.max.sm,temperature.gpu,power.draw --format=csv,noheader,nounits)" >> "$LOG"
