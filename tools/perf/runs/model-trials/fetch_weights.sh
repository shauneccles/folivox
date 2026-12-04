#!/usr/bin/env bash
# Model trials 2026-12-02 (in audio.cpp): download the trial weights from their official repositories at pinned
# revisions into $MT/<model>/, and check each LFS file's sha256 against the hub's. Writes $MT/weights.tsv.
set -euo pipefail
: "${SCRATCH_ROOT:?set SCRATCH_ROOT to the session scratch folder}"
MT=${MT:-$SCRATCH_ROOT/model-trials}
get() {  # model repo revision path [sha256]
  local model=$1 repo=$2 rev=$3 path=$4 want=${5:-}
  local dst="$MT/$model/$path" url="https://huggingface.co/$repo/resolve/$rev/$path"
  mkdir -p "$(dirname "$dst")"
  if [ ! -s "$dst" ] || { [ -n "$want" ] && [ ! -f "$dst.ok" ]; }; then
    curl -sSfL --retry 5 -C - -o "$dst" "$url" || curl -sSfL --retry 5 -o "$dst" "$url"
  fi
  local got; got=$(sha256sum "$dst" | cut -d' ' -f1)
  if [ -n "$want" ] && [ "$got" != "$want" ]; then echo "SHA MISMATCH $dst $got != $want"; exit 1; fi
  [ -n "$want" ] && touch "$dst.ok"
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$model" "$url" "$rev" "$path" "$got" "$(stat -c %s "$dst")" >> "$MT/weights.tsv.part"
}
rm -f "$MT/weights.tsv.part"
(
Z=2921b8821772b0bd10a04456863d21abf9d2f283
get zonos3 Zyphra/ZONOS3-Mini $Z gguf/backbone-ptq.gguf 66fceb6d73a8c30bde80249e4112bb308380ab7f3384fa11c8e4048115e4ceec
get zonos3 Zyphra/ZONOS3-Mini $Z gguf/zac-keep2.gguf 834e5b70b88294afc3c702a478487e0664dcc6b574c16fc6167d72444aabeafd
get zonos3 Zyphra/ZONOS3-Mini $Z gguf/spk-encoder.gguf 9539f340b70be246005403b9c254732e180e85e0b3c57fb1973f0d6bc6c59bdc
get zonos3 Zyphra/ZONOS3-Mini $Z README.md
) &
G=6ce7ba8b319aa35d385a9481d69fc03de14ac72f
( get qwen3-1.7b audio-cpp/audio.cpp-gguf $G Qwen3-TTS-12Hz-1.7B-Base-GGUF/qwen3-tts-12hz-1.7b-base-q8_0_v2.gguf 92641a8022d521efd79a5db45e952589b3f2b781680f9abfcf26f075d37b86c6 ) &
( get voxcpm2 audio-cpp/audio.cpp-gguf $G VoxCPM2-GGUF/voxcpm2-q8_0.gguf 8df1faf274e1bdeedef1fd9ddd6aba6632536f66f2e080991d2352af35ceef72 ) &
A=b57015b9e916ede150f4b168b4b882be37ad723f
( get audio8 audio-cpp/Audio8-TTS-Realistic-0.6b-GGUF $A audio8-tts-realistic-0.6b-q8_0.gguf e8a2402b50341b12316f94e78afd8b69d38010c5d3ba3878d64ca8f9ea90a930 ) &
L=9e6bc57acde4e3c9f3ccfe46697d8d5abafacbc8
(
for f in config.json generation_config.json lure.json merges.txt preprocessor_config.json tokenizer_config.json vocab.json \
         speech_tokenizer/config.json speech_tokenizer/configuration.json speech_tokenizer/preprocessor_config.json README.md; do
  get lure Tesslate/Lure-TTS-0.6B $L $f
done
get lure Tesslate/Lure-TTS-0.6B $L model.safetensors c622a133b4da4641d4313c6277ed610abb9f24b7a6b7537bda3a9ed004b9a858
get lure Tesslate/Lure-TTS-0.6B $L speech_tokenizer/model.safetensors 836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258
) &
# the reference the Lure check compares with: Qwen3-TTS 0.6B Base's small files only
Q=5d83992436eae1d760afd27aff78a71d676296fc
for f in config.json generation_config.json preprocessor_config.json tokenizer_config.json speech_tokenizer/config.json; do
  get qwen3-0.6b-base-ref Qwen/Qwen3-TTS-12Hz-0.6B-Base $Q $f
done
fail=0
for j in $(jobs -p); do wait "$j" || fail=1; done
[ "$fail" = 0 ] || { echo FETCH-FAILED; exit 1; }
sort -o "$MT/weights.tsv.part" "$MT/weights.tsv.part"
mv "$MT/weights.tsv.part" "$MT/weights.tsv"
echo FETCH-DONE
