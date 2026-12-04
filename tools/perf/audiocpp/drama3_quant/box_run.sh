#!/usr/bin/env bash
# Drama 3 expert requant trial (2026-12-03), rented box: fetch, convert, render, summarise.
#   BOX=A|B box_run.sh OUT        (env: W weights folder, default /data/weights; PY the image's Python)
# Box A: the studio's Q3_K_S file and Fish Audio's official checkpoint (fishaudio/drama-3 78e5ab79, the one
#   Jmica/Drama-3-GGUF V2 was made from), converted to IQ4_NL experts (convert_iq4nl.sh); renders d3-q3k (while the
#   conversion runs) and d3-iq4nl.
# Box B: Jmica/Drama-3-GGUF's Q3_K_S, Q4_K_S and Q2_K files (rev 060acc8e, the studio's pin; one profile, only the
#   expert type differs); renders d3-q3k, d3-q4k, d3-q2k.
# Every file is checked against its sha256 (Hugging Face's LFS ids). Each render is one lane: the whole model-trials
# chapter (51 fragments) per voice, both LibriVox voices, first take only, Whisper large-v3-turbo int8 QA, all experts
# on the card (D3_CPU_LAYERS=0), the studio's Folivox (homelab aae31030) for the request and session. Then analyze.py
# and compare.py against d3-q3k.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-/data/out}; W=${W:-/data/weights}; BOX=${BOX:?BOX=A or B}
export TRIAL_MW=$W/mw TRIAL_MT=$W/mt TRIAL_INPUTS=${TRIAL_INPUTS:-$here/inputs} D3_DIR=$W/mw/fish-drama3 D3_CPU_LAYERS=0
export HF_HUB_OFFLINE=1 FOLIVOX_NATIVE_THREADS=${FOLIVOX_NATIVE_THREADS:-12} TRIALS_DIR=${TRIALS_DIR:-$here}
PY=${PY:-python3}
mkdir -p "$OUT" "$D3_DIR"
get() {  # dest-dir repo revision path sha256
  local dst="$W/$1/$(basename "$4")"
  mkdir -p "$(dirname "$dst")"
  [ -s "$dst" ] || { curl -sSfL --retry 8 --retry-delay 5 --retry-all-errors -o "$dst.part" "https://huggingface.co/$2/resolve/$3/$4" && mv "$dst.part" "$dst"; } || return 1
  local got; got=$(sha256sum "$dst" | cut -d' ' -f1)
  [ -z "$5" ] || [ "$got" = "$5" ] || { echo "SHA MISMATCH $dst $got" >&2; return 1; }
  printf '%s\t%s\t%s\t%s\n' "$2" "$3" "$4" "$got" >> "$OUT/weights.tsv"
}
# The studio's Folivox (homelab/folivox:fork's FOLIVOX_COMMIT and tarball sha256)
FC=aae3103001c5619a3f83700a469ed69a2e11f3b9
curl -sSfL --retry 5 -o /data/folivox.tgz "https://codeload.github.com/shauneccles/folivox/tar.gz/$FC" || exit 1
echo "9914d7dd7665c69822bf5e9b55a4e6f686e39a6d015234e1b100122a65ad58b9  /data/folivox.tgz" | sha256sum -c - || exit 1
mkdir -p /data/folivox && tar -xzf /data/folivox.tgz -C /data/folivox --strip-components=1 || exit 1
export FOLIVOX_SRC=/data/folivox/src
WH=0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf J=Jmica/Drama-3-GGUF JR=060acc8e5d9e5d16baf647c775dfe1a1438f5f35
for f in config.json preprocessor_config.json tokenizer.json vocabulary.json; do
  get mw/whisper-large-v3-turbo mobiuslabsgmbh/faster-whisper-large-v3-turbo $WH $f "" || exit 1; done
get mw/whisper-large-v3-turbo mobiuslabsgmbh/faster-whisper-large-v3-turbo $WH model.bin \
  e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da || exit 1
get mw/campplus FunAudioLLM/Fun-CosyVoice3-0.5B-2512 29e01c4e8d000f4bcd70751be16fa94bf3d85a18 campplus.onnx \
  a6ac6a63997761ae2997373e2ee1c47040854b4b759ea41ec48e4e42df0f4d73 || exit 1
get mw/fish-drama3 $J $JR drama-3-backbone-8bit-experts-Q3_K_S.gguf \
  c3f86b7e831e05769f21561950d6604d48edda684aa123b7ca763314fc5a6223 || exit 1
echo "FETCH-BASE-DONE $(date -u +%T)"
render() {  # models...
  for m in "$@"; do
    for v in en-peter-yearsley en-anna-simon; do
      echo "RENDER START $m $v $(date -u +%T)"
      if "$PY" "$here/trial_d3q.py" --model "$m" --voice "$v" --start 0 --end 100000 --speed 3 --budget 1e9 \
           --out "$OUT/$m/$v" > "$OUT/$m-$v.log" 2>&1; then
        echo "RENDER DONE $m $v $(date -u +%T) $(grep -c '"id"' "$OUT/$m/$v/rows.jsonl" 2>/dev/null) rows"
      else
        echo "RENDER FAILED $m $v $(date -u +%T)"; tail -20 "$OUT/$m-$v.log"; echo "FAILED $m:$v" >> "$OUT/failed.txt"
      fi
    done
  done
}
if [ "$BOX" = A ]; then
  render d3-q3k & base=$!
  F=fishaudio/drama-3 FR=78e5ab79e49aa9a25abe8799eff2c4d73a1c3216
  for f in LICENSE README.md chat_template.jinja config.json model.safetensors.index.json special_tokens_map.json \
           tokenizer_config.json; do get official $F $FR $f "" || exit 1; done
  while read -r sha f; do get official $F $FR "$f" "$sha" || exit 1; done <<'SUMS'
74fc41c5a7151c6f350af8bd7e5d6e3accfcc7f3dfbfac23afd35af07052bb2f codec.pth
0e9b9db76b2f0389b04b6ef057a2ac3b89100b7e96f2dd7034d19580a09654d6 tokenizer.json
a1b7af15210d2eda2d75a2cf976295f80e345855b745b109aa3ce49d26a44497 model-00001-of-00015.safetensors
a95e113c6f32f8fcb23ecb618cd4384fad6358f3c0ac31cfbf352daf5370db94 model-00002-of-00015.safetensors
a34d0952d6369f5c73e6ae06138ef96bc6a3af9bb259c4e41425a33706cf5b68 model-00003-of-00015.safetensors
13ac368d87441a18752e424e485b711a115ea1084e3a18ab13276e73eedef8b4 model-00004-of-00015.safetensors
c432fa0dac97471f0d625bc67eb94fe084ca2e5ecd8865f457b751479b50e363 model-00005-of-00015.safetensors
661a31433747fa9d029632a61350ea9eb105bf7276d013ff0901b6a939fb2dcb model-00006-of-00015.safetensors
4a7574b5c238f424b37aa945a736da1994a26bd38b86bf3ec4abf524c0969cc8 model-00007-of-00015.safetensors
7fac6d1e899939eb03c9cf28a33b0bfd9c7a599298662f26d9a59d64c96d007f model-00008-of-00015.safetensors
fcf1313744ea5978e363b2bb49c3b66748d886d79f3ec102f4346a462385de4b model-00009-of-00015.safetensors
6db3f7cd9d49806ae4f17b6f6d17a0c8dd9686aee57728da1b50ec0c6139a629 model-00010-of-00015.safetensors
a9027ef4db30bb1875bd2bc93b80bae785c5943807efe63bf09834b66e49fc16 model-00011-of-00015.safetensors
c16fea955e973010064ff7bc907a6fa67821956e0de23f74807c31fb48339f3a model-00012-of-00015.safetensors
64861c8e1ee13a0cbb5ec9431f402cee33edcbcbc744ff63091fe3a997f0da19 model-00013-of-00015.safetensors
ba5319475a6258984143b69af8380f166df8179af90378f2f4e02694cad87baf model-00014-of-00015.safetensors
1e2ddf01c1be73fb19f3022c28e90d24e730c1bc759e5de78083afb39aab3fb7 model-00015-of-00015.safetensors
SUMS
  echo "FETCH-OFFICIAL-DONE $(date -u +%T)"
  "$here/convert_iq4nl.sh" "$W/official" "$D3_DIR/drama-3-backbone-8bit-experts-IQ4_NL.gguf" /data/work \
    > "$OUT/convert.log" 2>&1 || { tail -40 "$OUT/convert.log"; wait $base; exit 1; }
  grep -E '^[0-9a-f]{64} |convert:' "$OUT/convert.log"
  echo "CONVERT-DONE $(date -u +%T)"
  rm -rf "$W/official"  # 41.5 GB the renders don't need
  wait $base
  render d3-iq4nl
  models="d3-q3k d3-iq4nl"
else
  get mw/fish-drama3 $J $JR drama-3-backbone-8bit-experts-Q4_K_S.gguf \
    4ffc1028e0133497a551c5661a6b709639c4ac0da38b8d421ee51f52ab4b0574 || exit 1
  get mw/fish-drama3 $J $JR drama-3-backbone-8bit-experts-Q2_K.gguf \
    5cb86588eff6404f4482830cfd3d69713f27115c02530a29f772535262fb7826 || exit 1
  echo "FETCH-DONE $(date -u +%T)"
  render d3-q3k d3-q4k d3-q2k
  models="d3-q3k d3-q4k d3-q2k"
fi
P=""; for m in $models; do P="$P $m:en-peter-yearsley $m:en-anna-simon"; done
# shellcheck disable=SC2086
"$PY" "$TRIALS_DIR/analyze.py" --runs "$OUT" --inputs "$TRIAL_INPUTS" --samples "$OUT/samples" --summary "$OUT/summary.json" --pairs $P
"$PY" "$here/compare.py" "$OUT" d3-q3k > "$OUT/compare.json" && cat "$OUT/compare.json"
[ ! -s "$OUT/failed.txt" ]
