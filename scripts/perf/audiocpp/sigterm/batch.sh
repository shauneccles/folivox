#!/bin/bash
# usage: batch.sh "<version> <mode> <tag> [delay]" ...   (each arg one run)
# REPRO_DIR (required): the repro folder, mounted at /repro: run/ (this folder's files and b.wav), <version>/ (an
# audiocpp_server build with its libraries) and logs/. FOLIVOX_JOBS_HEADER (required): curl header file with the
# studio's token, for the guard (never printed). FOLIVOX_STUDIO_URL: default http://localhost:8765. IMG: the image.
set -u
R=${REPRO_DIR:?set REPRO_DIR to the repro folder}
HDR=${FOLIVOX_JOBS_HEADER:?set FOLIVOX_JOBS_HEADER to the studio header file}
guard() {
  while :; do
    n=$(curl -s -H @$HDR ${FOLIVOX_STUDIO_URL:-http://localhost:8765}/api/v2/jobs | python3 -c 'import json,sys; d=json.load(sys.stdin); print(sum(1 for j in d.get("jobs",[]) if j.get("state") not in ("done","error","cancelled","failed")))' 2>/dev/null)
    [ "$n" = "0" ] && return 0
    echo "studio job active ($n) or guard failed ($n): waiting 60 s"; sleep 60
  done
}
NAME=audiocpp-sigterm-repro
docker rm -f $NAME >/dev/null 2>&1
docker run -d --rm --name $NAME --gpus all --memory 32g --user 1000:1000 --ulimit core=0 \
  -v narrate-data:/data:ro -v $R:/repro --entrypoint sleep ${IMG:-homelab/folivox:fork} infinity >/dev/null
for run in "$@"; do
  guard
  docker exec $NAME bash /repro/run/repro.sh $run
done
docker rm -f $NAME >/dev/null
