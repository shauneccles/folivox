#!/usr/bin/env bash
# Model trials 2026-12-02 (in audio.cpp), rented box: every model and voice over the whole chapter, then the summary.
#   box_run.sh OUT            (env: PAIRS_A / PAIRS_B, two lanes run side by side on one 48 GB card; W weights folder)
# Each lane runs trial.py per MODEL:VOICE (Whisper int8 and one audiocpp_server per lane, as a render runs), with no turn
# budget. Speed and memory on a rented card are that card's: the studio's numbers come from am5 (turn.sh).
# Then lure_check.py (the no-GPU loader check, now with every file present) and analyze.py (QA, likeness, drift,
# samples). Exit 0 only when every pair finished.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-/data/out}; W=${W:-/data/weights}
export TRIAL_MT=$W/mt TRIAL_MW=$W/mw TRIAL_INPUTS=${TRIAL_INPUTS:-$here/inputs}
export HF_HUB_OFFLINE=1 FOLIVOX_NATIVE_THREADS=${FOLIVOX_NATIVE_THREADS:-12}
PY=${PY:-python3}
mkdir -p "$OUT"
V="en-peter-yearsley en-anna-simon"
# Drama 3 (about 25 GB) runs first in lane A, while lane B holds a smaller model: never two large models on the card at once.
PAIRS_A=${PAIRS_A:-$(for m in fish-drama3 cosyvoice3 zonos3 audio8 lure; do for v in $V; do printf '%s:%s ' $m $v; done; done)}
PAIRS_B=${PAIRS_B:-$(for m in fish-s2 qwen3-1.7b voxcpm2; do for v in $V; do printf '%s:%s ' $m $v; done; done)}
lane() {
  local name=$1; shift
  for p in "$@"; do
    local m=${p%%:*} v=${p#*:}
    echo "LANE $name START $p $(date -u +%T)"
    if "$PY" "$here/trial.py" --model "$m" --voice "$v" --start 0 --end 100000 --speed 3 --budget 1e9 \
         --out "$OUT/$m/$v" > "$OUT/$m-$v.log" 2>&1; then
      echo "LANE $name DONE $p $(date -u +%T) $(grep -c '"id"' "$OUT/$m/$v/rows.jsonl" 2>/dev/null) rows"
    else
      echo "LANE $name FAILED $p $(date -u +%T)"; tail -20 "$OUT/$m-$v.log"; echo "FAILED $p" >> "$OUT/failed.txt"
    fi
  done
}
"$PY" "$here/lure_check.py" "$W/mt/lure" "$W/mt/qwen3-0.6b-base-ref" "$OUT/lure-check.json" || echo "LURE-CHECK FAILED (see lure-check.json)"
lane A $PAIRS_A &
lane B $PAIRS_B &
wait
"$PY" "$here/analyze.py" --runs "$OUT" --inputs "$TRIAL_INPUTS" --samples "$OUT/samples" --summary "$OUT/summary.json"
[ ! -s "$OUT/failed.txt" ]
