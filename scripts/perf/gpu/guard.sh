#!/bin/sh
# The studio guard: exit 1 when the studio is busy (a job not in done/error/cancelled/failed, or an audiocpp_server in
# its container), 0 when it is idle.
#   guard.sh HEADER_FILE
# HEADER_FILE is a curl header file holding the studio's token (never printed).
# FOLIVOX_STUDIO_URL (default http://localhost:8765) and FOLIVOX_STUDIO_CONTAINER (default narrate-folivox-1) name the
# studio. PERF_HOLD_FILE (default $FOLIVOX_PERF_DIR/HOLD): while it exists the guard says busy; create it by hand when
# something outside the locks contends for the GPU, so no new run starts.
dir=${FOLIVOX_PERF_DIR:-${TALARIA_BIG_SCRATCH:-$HOME/.cache/folivox-perf}}
[ -e "${PERF_HOLD_FILE:-$dir/HOLD}" ] && exit 1
out=$(curl -s -m 10 -H @"$1" "${FOLIVOX_STUDIO_URL:-http://localhost:8765}/api/v2/jobs") || exit 1
echo "$out" | python3 -I -c 'import json,sys; j=json.load(sys.stdin).get("jobs",[]); sys.exit(1 if [x for x in j if x.get("state") not in ("done","error","cancelled","failed")] else 0)' || exit 1
docker top "${FOLIVOX_STUDIO_CONTAINER:-narrate-folivox-1}" -eo pid,args | grep -q audiocpp_server && exit 1
exit 0
