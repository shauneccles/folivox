#!/usr/bin/env bash
# Fish S2 slow AR at Q6_K and Q4_K (plan item 13), rented box: fetch, quantize, render, summarise.
#   box_run.sh OUT        (env: W weights folder, default /data/weights; PY the image's Python)
# 1. The official S2 q8_0 (audio-cpp/audio.cpp-gguf at the studio's pin f861648c, sha256-checked), Whisper
#    large-v3-turbo and CAM++ from their Hugging Face repositories, the same files as am5's model-weights copies.
# 2. quantize.sh: q6_k and q4_k with upstream's recipe (only the 36 backbone layers change type).
# 3. Two lanes side by side, one per LibriVox voice: q8_0, q6k, q4k over the whole chapter (trial_quant.py: the
#    model-trials harness, Whisper QA per fragment, same seeds per fragment for every model).
# 4. analyze.py (QA, WER/CER, likeness, drift, samples) and compare.py (per-fragment pairs against q8_0).
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-/data/out}; W=${W:-/data/weights}
export TRIAL_MW=$W/mw TRIAL_MT=$W/mt TRIAL_INPUTS=${TRIAL_INPUTS:-$here/inputs} QUANT_DIR=$W/mq
export HF_HUB_OFFLINE=1 FOLIVOX_NATIVE_THREADS=${FOLIVOX_NATIVE_THREADS:-12} TRIALS_DIR=${TRIALS_DIR:-$here}
PY=${PY:-python3}
mkdir -p "$OUT" "$W/mq"
get() {  # dest-dir repo revision path sha256 [name]
  local dst="$W/$1/${6:-$4}"
  mkdir -p "$(dirname "$dst")"
  [ -s "$dst" ] || { curl -sSfL --retry 8 --retry-delay 5 --retry-all-errors -o "$dst.part" "https://huggingface.co/$2/resolve/$3/$4" && mv "$dst.part" "$dst"; }
  local got; got=$(sha256sum "$dst" | cut -d' ' -f1)
  [ -z "$5" ] || [ "$got" = "$5" ] || { echo "SHA MISMATCH $dst $got" >&2; return 1; }
  printf '%s\t%s\t%s\t%s\n' "$2" "$3" "$4" "$got" >> "$OUT/weights.tsv"
}
F=f861648c0c1f4da9f18e9a0ce5e217b0679bb2f5 WH=0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf
get mw/s2pro-q8 audio-cpp/audio.cpp-gguf $F Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf \
  4ffc169447b7a26df8bf49e8637adb4000bfa763a22c018b6c03968564259d0b fish-audio-s2-pro-q8_0.gguf || exit 1
for f in config.json preprocessor_config.json tokenizer.json vocabulary.json; do
  get mw/whisper-large-v3-turbo mobiuslabsgmbh/faster-whisper-large-v3-turbo $WH $f "" || exit 1; done
get mw/whisper-large-v3-turbo mobiuslabsgmbh/faster-whisper-large-v3-turbo $WH model.bin \
  e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da || exit 1
get mw/campplus FunAudioLLM/Fun-CosyVoice3-0.5B-2512 29e01c4e8d000f4bcd70751be16fa94bf3d85a18 campplus.onnx \
  a6ac6a63997761ae2997373e2ee1c47040854b4b759ea41ec48e4e42df0f4d73 || exit 1
echo "FETCH-DONE $(date -u +%T)"
"$here/quantize.sh" /opt/audiocpp/bin/audiocpp_gguf "$W/mw/s2pro-q8/fish-audio-s2-pro-q8_0.gguf" "$W/mq" q6_k q4_k \
  > "$OUT/quantize.log" 2>&1 || { tail -30 "$OUT/quantize.log"; exit 1; }
grep -E '^[0-9a-f]{64} ' "$OUT/quantize.log"
echo "QUANTIZE-DONE $(date -u +%T)"
lane() {
  local v=$1
  for m in fish-s2 fish-s2-q6k fish-s2-q4k; do
    echo "LANE $v START $m $(date -u +%T)"
    if "$PY" "$here/trial_quant.py" --model "$m" --voice "$v" --start 0 --end 100000 --speed 3 --budget 1e9 \
         --out "$OUT/$m/$v" > "$OUT/$m-$v.log" 2>&1; then
      echo "LANE $v DONE $m $(date -u +%T) $(grep -c '"id"' "$OUT/$m/$v/rows.jsonl" 2>/dev/null) rows"
    else
      echo "LANE $v FAILED $m $(date -u +%T)"; tail -20 "$OUT/$m-$v.log"; echo "FAILED $m:$v" >> "$OUT/failed.txt"
    fi
  done
}
lane en-peter-yearsley &
lane en-anna-simon &
wait
P="fish-s2:en-peter-yearsley fish-s2:en-anna-simon fish-s2-q6k:en-peter-yearsley fish-s2-q6k:en-anna-simon"
P="$P fish-s2-q4k:en-peter-yearsley fish-s2-q4k:en-anna-simon"
# shellcheck disable=SC2086
"$PY" "$TRIALS_DIR/analyze.py" --runs "$OUT" --inputs "$TRIAL_INPUTS" --samples "$OUT/samples" --summary "$OUT/summary.json" --pairs $P
"$PY" "$here/compare.py" "$OUT" > "$OUT/compare.json" && cat "$OUT/compare.json"
[ ! -s "$OUT/failed.txt" ]
