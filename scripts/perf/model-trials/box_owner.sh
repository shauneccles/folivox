#!/usr/bin/env bash
# Model trials 2026-12-02 (owner-only models) on a rented box: the whole quality trial in one dstack job.
#   bash /workflow/box_owner.sh MODEL VOICE...      MODEL: tontaube | raon
# The job's image is the model's trial image (ghcr.io/talaria-works/tts-trial-tontaube or tts-trial-raon) with the QA
# harness's Python beside it (QA_PY, default /opt/qa/bin/python, whose wrapper puts xall's Folivox, /opt/folivox/src,
# on PYTHONPATH; trial.py looks for the voices under /xall/src, so that path is linked to it). /workflow holds this script, fragments.json,
# trial.py, trial_owner.py and analyze.py (dstack's inline files). Only public-domain text and Folivox's LibriVox
# voices are used. For raon, /workflow also holds raon_server.py: the image's /opt/model/start.sh fetches the weights
# and runs it (MODEL_SERVER).
#  1. Whisper large-v3-turbo (CTranslate2) and CAM++ from their Hugging Face repositories, sha256-checked, into /mw.
#  2. The model's own server on 127.0.0.1:8080 (its weights fetched from the official source at first start).
#  3. trial_owner.py for each voice over the whole chapter (no budget: the box is ours), then analyze.py (QA, drift,
#     likeness, samples).
#  4. The results into the job log between markers, for get_logs: summary.json, every rows.jsonl and turns.jsonl, and
#     the samples as a base64 tar. On a failure the job sleeps for an hour so run_exec can look at it.
set -uo pipefail
MODEL=$1; shift
QA_PY=${QA_PY:-/opt/qa/bin/python}
W=/workflow
fail() { echo "BOX-FAIL $*"; tail -50 /out/server.log 2>/dev/null; sleep 3600; exit 1; }
mkdir -p /inputs /mw/whisper-large-v3-turbo /mw/campplus /out /samples
cp "$W/fragments.json" /inputs/
mkdir -p /trials /xall && cp "$W/trial.py" "$W/trial_owner.py" "$W/analyze.py" /trials/
[ -e /xall/src ] || ln -s /opt/folivox/src /xall/src
get() {  # dest repo revision path sha256
  curl -sSfL --retry 8 --retry-delay 5 --retry-all-errors -o "$1" "https://huggingface.co/$2/resolve/$3/$4" || return 1
  [ -z "${5:-}" ] || [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$5" ] || { echo "SHA MISMATCH $1"; return 1; }
}
WH=0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf
for f in config.json preprocessor_config.json tokenizer.json vocabulary.json; do
  get /mw/whisper-large-v3-turbo/$f mobiuslabsgmbh/faster-whisper-large-v3-turbo $WH $f || fail "fetch $f"; done
get /mw/whisper-large-v3-turbo/model.bin mobiuslabsgmbh/faster-whisper-large-v3-turbo $WH model.bin \
  e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da || fail "fetch whisper"
get /mw/campplus/campplus.onnx FunAudioLLM/Fun-CosyVoice3-0.5B-2512 29e01c4e8d000f4bcd70751be16fa94bf3d85a18 campplus.onnx \
  a6ac6a63997761ae2997373e2ee1c47040854b4b759ea41ec48e4e42df0f4d73 || fail "fetch campplus"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
t0=$(date +%s)
case $MODEL in
  tontaube) TTS_PORT=8080 /usr/local/bin/entrypoint.sh serve > /out/server.log 2>&1 & ;;
  raon) MODEL_SERVER=$W/raon_server.py MODEL_PORT=8080 /opt/model/start.sh > /out/server.log 2>&1 & ;;
  *) fail "unknown model $MODEL" ;;
esac
for _ in $(seq 1 3600); do
  curl -sf -m 5 http://127.0.0.1:8080/readyz >/dev/null 2>&1 && break
  kill -0 $! 2>/dev/null || fail "server exited"
  sleep 1
done
curl -sf -m 5 http://127.0.0.1:8080/readyz >/dev/null || fail "server not ready after an hour"
echo "READY after $(( $(date +%s) - t0 )) s (first start: includes the weights download)"
# a warm restart would time the cold load properly; the studio's cold load is measured on am5 at the end
for v in "$@"; do
  PYTHONPATH=/xall/src "$QA_PY" /trials/trial_owner.py --model "$MODEL" --url http://127.0.0.1:8080 --voice "$v" \
    --start 0 --end 1000000 --speed 3 --budget 100000 --out "/out/$MODEL/$v" || fail "trial $v"
done
PYTHONPATH=/xall/src TRIAL_MW=/mw "$QA_PY" /trials/analyze.py --runs /out --inputs /inputs --samples /samples \
  --summary /out/summary.json || fail analyze
emit() {  # name file: the file base64 between markers that carry its size and sha256 (decoded and checked on am5)
  echo "==OWNER-TRIAL-BEGIN $1 bytes=$(stat -c %s "$2") sha256=$(sha256sum "$2" | cut -d' ' -f1)=="
  base64 -w 120 "$2"; echo "==OWNER-TRIAL-END $1=="
}
tar -C /out -czf /tmp/results.tar.gz summary.json "$MODEL"/*/rows.jsonl "$MODEL"/*/turns.jsonl
tar -C /samples -cf /tmp/samples.tar .
emit results.tar.gz /tmp/results.tar.gz
emit samples.tar /tmp/samples.tar
echo BOX-DONE
