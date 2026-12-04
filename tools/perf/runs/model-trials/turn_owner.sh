#!/usr/bin/env bash
# Model trials 2026-12-02 (owner-only models): one GPU turn, run under the three locks by run_owner.sh.
#   turn_owner.sh MODEL VOICE START END SPEED [BUDGET]      MODEL: tontaube | raon
# The same guards as turn.sh (dmesg, hs-decide, the card nearly idle, no audiocpp_server in the studio). Then the
# model's own container starts on the trials-b network (studio.slice; cold load timed from docker run to /readyz),
# trial_owner.py runs in the model-trials-b sandbox against it with Windows' GPU memory sampled around it
# (win_wrap.py), and the model's container is stopped (its log kept next to the run's rows).
set -uo pipefail
: "${BIG_SCRATCH:?BIG_SCRATCH: the large scratch folder of this session (model-trials/, model-weights/, the gate and the perf lock)}"
INPUTS=${INPUTS:-$(cd "$(dirname "$0")/../../../.." && pwd)/docs/perf/2026-12-02-model-trials/inputs}
XALL=${XALL:-$(cd "$(dirname "$0")/../../../.." && pwd)/../xall}
here=$(cd "$(dirname "$0")" && pwd)
MT=${MT:-$BIG_SCRATCH/model-trials}
RUNS=$MT/runs-owner; mkdir -p "$RUNS"; LOG=$RUNS/turns.log
MW=$BIG_SCRATCH/model-weights  # never narrate-data
model=$1 voice=$2 start=$3 end=$4 speed=$5 budget=${6:-300}
PAIR_MAX_MIB=${PAIR_MAX_MIB:-3200} PAIR_MAX_W=${PAIR_MAX_W:-120}
TONTAUBE_IMAGE=${TONTAUBE_IMAGE:?the tts-trial-tontaube image from talaria-works/tts-trial-images}
RAON_IMAGE=${RAON_IMAGE:?the tts-trial-raon image from talaria-works/tts-trial-images}
. "$here/../audiocpp_gpu_guard.sh"
if docker top narrate-folivox-1 -eo pid,args 2>/dev/null | grep -q audiocpp_server; then
  echo "DEFER-STUDIO $(date -u +%T)" >> "$LOG"; exit 96
fi
docker network inspect trials-b >/dev/null 2>&1 || docker network create trials-b >/dev/null
if ! docker ps --format '{{.Names}}' | grep -qx model-trials-b; then
  docker rm -f model-trials-b >/dev/null 2>&1
  docker run -d --name model-trials-b --network trials-b --cgroup-parent=studio.slice --memory 16g --ulimit core=0 --gpus all --entrypoint sleep -u 0 \
    -v "$MW:/mw:ro" -v "$RUNS:/out" -v "$here:/trials:ro" \
    -v "$XALL/src":/xall/src:ro \
    -v "$INPUTS":/inputs:ro \
    -e PYTHONPATH=/xall/src -e HF_HUB_OFFLINE=1 -e NVIDIA_DRIVER_CAPABILITIES=compute,utility \
    -e HOME=/out/home -e XDG_CACHE_HOME=/out/cache -e XDG_CONFIG_HOME=/out/config -e TMPDIR=/out/tmp \
    homelab/folivox:fork infinity >/dev/null
  docker exec model-trials-b mkdir -p /out/home /out/cache /out/config /out/tmp
  docker exec model-trials-b chown -R 1000:1000 /out/home /out/cache /out/config /out/tmp
fi
docker rm -f trial-backend-b >/dev/null 2>&1
# GPU lock rule (2026-12-02, after the 11:35 breach): every GPU process has a hard limit inside its own container, so it
# ends before this turn's locks can drop, and the model's container never outlives the turn.
trap 'docker rm -f trial-backend-b model-trials-b >/dev/null 2>&1' EXIT  # nothing idles between turns
TURN_S=${TURN_S:-560}  # the backend's own limit; the trial's limit is what is left of it after the cold load
common=(--name trial-backend-b --network trials-b --cgroup-parent=studio.slice --memory 16g --ulimit core=0 --gpus all --shm-size 2g
        -p 127.0.0.1:18080:8080 -e NVIDIA_DRIVER_CAPABILITIES=compute,utility)
case $model in
  tontaube)
    # the lite backend (int4) at the release's defaults; weights from the HF cache preflight filled, offline
    docker run -d "${common[@]}" -v "$MT/tontaube/hf:/root/.cache/huggingface" -v "$MT/tontaube/cache:/root/.cache/tontaube" \
      -e HF_HUB_OFFLINE=1 -e TTS_PORT=8080 --entrypoint timeout "$TONTAUBE_IMAGE" -k 10 "$TURN_S" \
      /usr/local/bin/entrypoint.sh serve >/dev/null ;;
  raon)
    docker run -d "${common[@]}" -v "$MT/raon:/w:ro" -v "$here:/trial:ro" -e HF_HUB_OFFLINE=1 --entrypoint timeout \
      "$RAON_IMAGE" -k 10 "$TURN_S" python /trial/raon_server.py --weights /w --ckpt "${RAON_CKPT:-full/model_520000.pt}" \
      --port 8080 >/dev/null ;;
  *) echo "unknown model $model"; exit 2 ;;
esac
t0=$(date +%s.%N); ok=0
for _ in $(seq 1 "$TURN_S"); do
  if curl -sf -m 5 http://127.0.0.1:18080/readyz >/dev/null 2>&1; then ok=1; break; fi
  docker ps --format '{{.Names}}' | grep -qx trial-backend-b || break
  sleep 1
done
load_s=$(python3 -c "import time;print(round(time.time()-$t0,2))")
mkdir -p "$RUNS/$model/$voice"
stamp=$(date -u +%Y%m%dT%H%M%S)
if [ "$ok" != 1 ]; then
  docker logs trial-backend-b > "$RUNS/$model/$voice/backend-$stamp.log" 2>&1
  docker rm -f trial-backend-b >/dev/null 2>&1
  echo "BACKEND-FAIL $model $(date -u +%T) after ${load_s}s" | tee -a "$LOG"; exit 3
fi
rest=$(python3 -c "print(max(60, int($TURN_S - $load_s - 15)))")
echo "TURN $model $voice $start-$end speed=$speed load=${load_s}s limit=${rest}s $(date -u +%T)" >> "$LOG"
python3 "$here/win_wrap.py" "$RUNS/win.jsonl" "$model/$voice/$start-$end" -- \
  docker exec -u 1000:1000 model-trials-b timeout -k 10 "$rest" /opt/folivox/bin/python /trials/trial_owner.py --model "$model" \
    --url http://trial-backend-b:8080 --voice "$voice" --start "$start" --end "$end" --speed "$speed" \
    --budget "$budget" --load-s "$load_s" --out "/out/$model/$voice" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
docker logs trial-backend-b > "$RUNS/$model/$voice/backend-$stamp.log" 2>&1
docker rm -f trial-backend-b >/dev/null 2>&1
echo "END $model $voice rc=$rc $(date -u +%T)" >> "$LOG"
exit "$rc"
