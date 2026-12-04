#!/bin/bash
# usage: batch.sh "<version> <mode> <tag> [delay]" ...   (each arg one run)
set -u
R=${R:-${SCRATCH_ROOT:?set SCRATCH_ROOT to the session scratch folder}/audiocpp-repro}
HDR=${HDR:?set HDR to the curl header file holding the studio token}
guard() {
  while :; do
    n=$(curl -s -H @$HDR http://localhost:8765/api/v2/jobs | python3 -c 'import json,sys; d=json.load(sys.stdin); print(sum(1 for j in d.get("jobs",[]) if j.get("state") not in ("done","error","cancelled","failed")))' 2>/dev/null)
    [ "$n" = "0" ] && return 0
    echo "studio job active ($n) or guard failed ($n): waiting 60 s"; sleep 60
  done
}
NAME=audiocpp-sigterm-repro
docker rm -f $NAME >/dev/null 2>&1
docker run -d --rm --name $NAME --gpus all --user 1000:1000 --ulimit core=0 \
  -v narrate-data:/data:ro -v $R:/repro --entrypoint sleep ${IMG:-homelab/folivox:fork} infinity >/dev/null
for run in "$@"; do
  guard
  docker exec $NAME bash /repro/run/repro.sh $run
done
docker rm -f $NAME >/dev/null
