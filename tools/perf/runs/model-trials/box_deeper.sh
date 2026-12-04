#!/usr/bin/env bash
# Deeper trial 2026-12-02/03 (VoxCPM2 and Qwen3-TTS 1.7B against CosyVoice 3, S2 and Drama 3), one rented box.
#   box_deeper.sh OUT      env: LANE_A, LANE_B, LANE_C: space-separated items MODEL:VOICE:START[:ONLY]
# Each lane runs trial.py per item (Whisper int8 and one audiocpp_server per lane, as a render runs) over the whole
# Scandal in Bohemia (inputs-full: 355 fragments) from START, with up to RETAKES retakes of a failed first take (the
# studio's next seeds). ONLY limits an item to some fragment ids (a baseline's failed fragments from the earlier run,
# whose rows are reused), into OUT/_prefix/MODEL/VOICE. Then analyze.py. Results stay on the box for run_exec to copy.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-/data/out}; W=${W:-/data/weights}
export TRIAL_MT=$W/mt TRIAL_MW=$W/mw TRIAL_INPUTS=${TRIAL_INPUTS:-$here/inputs}
export HF_HUB_OFFLINE=1 FOLIVOX_NATIVE_THREADS=${FOLIVOX_NATIVE_THREADS:-12}
PY=${PY:-python3}
mkdir -p "$OUT"
lane() {
  local name=$1; shift
  for it in "$@"; do
    IFS=: read -r m v start only <<< "$it"
    local d="$OUT/$m/$v" log="$OUT/$m-$v.log"
    # a baseline's earlier failures, rerun with retakes: kept apart from the chapter's rows (analyze skips _prefix)
    if [ -n "$only" ]; then d="$OUT/_prefix/$m/$v"; log="$OUT/_prefix-$m-$v.log"; fi
    echo "LANE $name START $it $(date -u +%T)"
    if "$PY" "$here/trial.py" --model "$m" --voice "$v" --start "${start:-0}" --end 100000 --speed 3 --budget 1e9 \
         --retakes "${RETAKES:-2}" ${only:+--only "$only"} --out "$d" > "$log" 2>&1; then
      echo "LANE $name DONE $it $(date -u +%T) $(grep -c '"id"' "$d/rows.jsonl" 2>/dev/null) rows"
    else
      echo "LANE $name FAILED $it $(date -u +%T)"; tail -20 "$log"; echo "FAILED $it" >> "$OUT/failed.txt"
    fi
  done
}
# shellcheck disable=SC2086
lane A ${LANE_A:-} &
# shellcheck disable=SC2086
lane B ${LANE_B:-} &
# shellcheck disable=SC2086
lane C ${LANE_C:-} &
wait
"$PY" "$here/analyze.py" --runs "$OUT" --inputs "$TRIAL_INPUTS" --samples "$OUT/samples" --summary "$OUT/summary.json"
[ ! -s "$OUT/failed.txt" ]
