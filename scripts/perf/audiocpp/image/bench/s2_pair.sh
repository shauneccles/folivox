#!/usr/bin/env bash
# Usage: s2_pair.sh OUT LABEL_A VARIANT_A LABEL_B VARIANT_B [s2_bench.py arguments...]
# The image's audiocpp_s2_pair.sh (scripts/perf, 2026-12-01): a paired Fish S2 A/B, two s2_bench.py runs back to back, then
# s2_token_check.py (B against A). VARIANT_* is a folder under /opt/audiocpp (or a server path). Each run dumps its codes with
# AUDIOCPP_FISH_DUMP_CODES, which only a build with patch 0001 honours; without dumps the check compares the WAV takes bit for bit.
# Results go to OUT/LABEL_*, the log to OUT/pair-LABEL_B.log; exit 1 if either bench run failed. No am5 guards (locks, dmesg, hs-decide): a rented box is ours alone.
set -u
out=$1 la=$2 va=$3 lb=$4 vb=$5; shift 5
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$out"; LOG=$out/pair-$lb.log; fail=0
echo "START $(date -u +%T) gpu=$(nvidia-smi --query-gpu=name,memory.used,clocks.sm,clocks.max.sm,temperature.gpu,power.draw --format=csv,noheader)" >> "$LOG"
for pair in "$la:$va" "$lb:$vb"; do
  label=${pair%%:*} variant=${pair#*:}
  mkdir -p "$out/$label"; rm -f "$out/$label/codes.txt"
  echo "RUN $label ($variant) $(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)" >> "$LOG"
  python3 "$here/s2_bench.py" --variant "$variant" --env "AUDIOCPP_FISH_DUMP_CODES=$out/$label/codes.txt" \
    --label "$label" --out "$out/$label" "$@" >> "$LOG" 2>&1
  rc=$?; [ $rc = 0 ] || fail=1
  echo "done $label rc=$rc $(date -u +%T)" >> "$LOG"
done
echo "IDENTITY" >> "$LOG"
python3 "$here/s2_token_check.py" "$out/$la" "$out/$lb" >> "$LOG" 2>&1
echo "identity rc=$?" >> "$LOG"
echo "END $(date -u +%T) gpu=$(nvidia-smi --query-gpu=memory.used,clocks.sm,temperature.gpu,power.draw --format=csv,noheader)" >> "$LOG"
exit $fail   # a bench run failed (an identity difference alone is a result, not a failure)
