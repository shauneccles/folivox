#!/usr/bin/env bash
# Model trials 2026-12-02 (in audio.cpp), rented box: the weights from their official Hugging Face repositories at pinned
# revisions, each LFS file checked against the hub's sha256, laid out as am5 has them: $W/mt (trial weights, as
# fetch_weights.sh) and $W/mw (the studio's engine weights, the same files as am5's model-weights copies).
#   box_fetch.sh [W]     (default /data/weights; writes $W/weights.tsv)
set -euo pipefail
W=${1:-/data/weights}
mkdir -p "$W"
get() {  # dest-dir repo revision path [sha256 [file name under dest-dir, default path]]
  local dir=$1 repo=$2 rev=$3 path=$4 want=${5:-} name=${6:-$4}
  # FETCH_ONLY: space-separated dest dirs to fetch (a box that runs only some models); empty fetches all
  if [ -n "${FETCH_ONLY:-}" ] && [[ " $FETCH_ONLY " != *" $dir "* ]]; then return 0; fi
  local dst="$W/$dir/$name"
  mkdir -p "$(dirname "$dst")"
  if [ ! -s "$dst" ]; then
    curl -sSfL --retry 8 --retry-delay 5 --retry-all-errors --limit-rate 60M -o "$dst.part" \
      "https://huggingface.co/$repo/resolve/$rev/$path"
    mv "$dst.part" "$dst"
  fi
  local got; got=$(sha256sum "$dst" | cut -d' ' -f1)
  if [ -n "$want" ] && [ "$got" != "$want" ]; then echo "SHA MISMATCH $dst $got != $want" >&2; exit 1; fi
  printf '%s\t%s\t%s\t%s\t%s\n' "$dir" "$repo" "$rev" "$path" "$got" >> "$W/weights.tsv"
}
: > "$W/weights.tsv"
G=6ce7ba8b319aa35d385a9481d69fc03de14ac72f   # audio-cpp/audio.cpp-gguf, trial models
F=f861648c0c1f4da9f18e9a0ce5e217b0679bb2f5   # audio-cpp/audio.cpp-gguf, the studio's pinned CosyVoice 3 and S2 Pro builds
Z=2921b8821772b0bd10a04456863d21abf9d2f283; A=b57015b9e916ede150f4b168b4b882be37ad723f
L=9e6bc57acde4e3c9f3ccfe46697d8d5abafacbc8; Q=5d83992436eae1d760afd27aff78a71d676296fc
get mw/cosyvoice3 audio-cpp/audio.cpp-gguf $F CosyVoice3-GGUF/cosyvoice3-q8_0.gguf ff31bb29ba5723809ec817c9fcc09a5f88d5d8ef6cfbc623edb5a7d7be8a6fca cosyvoice3-q8_0.gguf
get mw/s2pro-q8 audio-cpp/audio.cpp-gguf $F Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf 4ffc169447b7a26df8bf49e8637adb4000bfa763a22c018b6c03968564259d0b fish-audio-s2-pro-q8_0.gguf
WH=0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf
for f in config.json preprocessor_config.json tokenizer.json vocabulary.json; do
  get mw/whisper-large-v3-turbo mobiuslabsgmbh/faster-whisper-large-v3-turbo $WH $f; done
get mw/whisper-large-v3-turbo mobiuslabsgmbh/faster-whisper-large-v3-turbo $WH model.bin e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da
# Drama 3: Folivox's catalog build drama3-native-q3 (Q3_K_S experts, Q8_0 backbone), Fish Audio Community License
get mw/drama3 Jmica/Drama-3-GGUF 060acc8e5d9e5d16baf647c775dfe1a1438f5f35 drama-3-backbone-8bit-experts-Q3_K_S.gguf c3f86b7e831e05769f21561950d6604d48edda684aa123b7ca763314fc5a6223
get mw/campplus FunAudioLLM/Fun-CosyVoice3-0.5B-2512 29e01c4e8d000f4bcd70751be16fa94bf3d85a18 campplus.onnx a6ac6a63997761ae2997373e2ee1c47040854b4b759ea41ec48e4e42df0f4d73
get mt/zonos3 Zyphra/ZONOS3-Mini $Z gguf/backbone-ptq.gguf 66fceb6d73a8c30bde80249e4112bb308380ab7f3384fa11c8e4048115e4ceec
get mt/zonos3 Zyphra/ZONOS3-Mini $Z gguf/zac-keep2.gguf 834e5b70b88294afc3c702a478487e0664dcc6b574c16fc6167d72444aabeafd
get mt/zonos3 Zyphra/ZONOS3-Mini $Z gguf/spk-encoder.gguf 9539f340b70be246005403b9c254732e180e85e0b3c57fb1973f0d6bc6c59bdc
get mt/qwen3-1.7b audio-cpp/audio.cpp-gguf $G Qwen3-TTS-12Hz-1.7B-Base-GGUF/qwen3-tts-12hz-1.7b-base-q8_0_v2.gguf 92641a8022d521efd79a5db45e952589b3f2b781680f9abfcf26f075d37b86c6
get mt/voxcpm2 audio-cpp/audio.cpp-gguf $G VoxCPM2-GGUF/voxcpm2-q8_0.gguf 8df1faf274e1bdeedef1fd9ddd6aba6632536f66f2e080991d2352af35ceef72
get mt/audio8 audio-cpp/Audio8-TTS-Realistic-0.6b-GGUF $A audio8-tts-realistic-0.6b-q8_0.gguf e8a2402b50341b12316f94e78afd8b69d38010c5d3ba3878d64ca8f9ea90a930
for f in config.json generation_config.json lure.json merges.txt preprocessor_config.json tokenizer_config.json vocab.json \
         speech_tokenizer/config.json speech_tokenizer/configuration.json speech_tokenizer/preprocessor_config.json; do
  get mt/lure Tesslate/Lure-TTS-0.6B $L $f; done
get mt/lure Tesslate/Lure-TTS-0.6B $L model.safetensors c622a133b4da4641d4313c6277ed610abb9f24b7a6b7537bda3a9ed004b9a858
get mt/lure Tesslate/Lure-TTS-0.6B $L speech_tokenizer/model.safetensors 836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258
for f in config.json generation_config.json preprocessor_config.json tokenizer_config.json speech_tokenizer/config.json; do
  get mt/qwen3-0.6b-base-ref Qwen/Qwen3-TTS-12Hz-0.6B-Base $Q $f; done
echo FETCH-DONE
