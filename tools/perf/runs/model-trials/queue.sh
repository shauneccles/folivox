#!/usr/bin/env bash
# Model trials 2026-12-02 (in audio.cpp): run turns until every MODEL:VOICE pair has all its fragments.
#   queue.sh MODEL:VOICE ...     (MAX_TURNS per pair, default 12)
# The first turn of a pair also times the speed passage (3 warm repeats). A deferred turn (exit 96-99: studio busy,
# card busy, hs-decide, dmesg) waits 120 s and tries again; any other failure stops the pair. Start it as a background
# command: each turn's GPU process ends inside its own container timeout, never by this script being killed.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
: "${SCRATCH_ROOT:?set SCRATCH_ROOT to the session scratch folder}"
MT=${MT:-$SCRATCH_ROOT/model-trials}
RUNS=$MT/runs-audiocpp
total=$(python3 -c "import json;print(len(json.load(open('$here/../../../../docs/perf/2026-12-02-model-trials/inputs/fragments.json'))['fragments']))")
for pair in "$@"; do
  model=${pair%%:*} voice=${pair#*:}
  for t in $(seq 1 "${MAX_TURNS:-12}"); do
    next=$(python3 - "$RUNS/$model/$voice/rows.jsonl" "$total" <<'EOF'
import json, sys
from pathlib import Path
p, n = Path(sys.argv[1]), int(sys.argv[2])
done = {json.loads(l)["index"] for l in p.read_text().splitlines() if l.strip()} if p.exists() else set()
print(next((i for i in range(n) if i not in done), -1))
EOF
)
    [ "$next" = -1 ] && { echo "DONE $pair"; break; }
    speed=0
    grep -q '"speed_runs": \[{' "$RUNS/$model/$voice/turns.jsonl" 2>/dev/null || speed=3
    echo "QUEUE $pair turn $t from $next speed=$speed $(date -u +%T)"
    "$here/run.sh" "$model" "$voice" "$next" "$total" "$speed" "${BUDGET:-330}"
    rc=$?
    case $rc in
      0) sleep 20 ;;  # let other lock holders in between turns
      96|97|99) echo "DEFER rc=$rc"; sleep 120 ;;
      *) echo "FAIL $pair rc=$rc"; break ;;
    esac
  done
done
echo QUEUE-END
