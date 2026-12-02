#!/usr/bin/env bash
# Usage: cli_repro.sh OUT MAIN_VARIANT BRANCH_VARIANT...
# The image's audiocpp_cli_repro.sh (scripts/perf, 2026-12-01): the upstream PR bodies' reproduce command, verbatim, with
# MAIN_VARIANT's audiocpp_cli as build-main and each BRANCH_VARIANT's as build (folders under /opt/audiocpp). OUT/repro is the
# stand-in repo root: models/ links to the S2 q8_0 GGUF ($S2_GGUF, fetch_weights.sh), assets/resources/b.wav and model_specs come
# with the variants. Both sha256s per branch go to OUT/repro.log.
set -u
out=$1 main=$2; shift 2
root=${AUDIOCPP_ROOT:-/opt/audiocpp}
gguf=${S2_GGUF:-/models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf}
rp=$out/repro LOG=$out/repro.log
mkdir -p "$rp/models/Fish-Audio-S2-Pro-GGUF" "$rp/assets/resources" "$rp/build-main/bin" "$rp/build/bin"
ln -sfn "$gguf" "$rp/models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf"
cp "$root/assets/resources/b.wav" "$rp/assets/resources/"
rm -rf "$rp/model_specs"; cp -r "$root/$main/bin/model_specs" "$rp/"
cp "$root/$main/bin/audiocpp_cli" "$rp/build-main/bin/"
cat > "$rp/repro-cmd.sh" <<'EOF'
for b in build-main build; do
  ./$b/bin/audiocpp_cli --task clon --family fish_audio \
    --model models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf --backend cuda --seed 7 \
    --text "The final render is ready for review. It took most of the night, but every chapter is in." \
    --voice-ref assets/resources/b.wav \
    --reference-text "Some call me nature. Others call me Mother Nature." \
    --out "out-$b.wav"
done
sha256sum out-build-main.wav out-build.wav   # the two hashes match
EOF
for b in "$@"; do
  cp "$root/$b/bin/audiocpp_cli" "$rp/build/bin/audiocpp_cli"; rm -f "$rp"/out-*.wav
  echo "REPRO $b against $main $(date -u +%T)" >> "$LOG"
  (cd "$rp" && bash repro-cmd.sh) > "$out/repro-$b.out" 2>&1
  echo "rc=$?" >> "$LOG"; grep -E '^[0-9a-f]{64}' "$out/repro-$b.out" >> "$LOG"
done
