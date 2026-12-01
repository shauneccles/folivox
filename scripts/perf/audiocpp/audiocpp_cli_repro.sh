#!/usr/bin/env bash
# Usage: flock ... (the three GPU locks) scripts/perf/audiocpp/audiocpp_cli_repro.sh SB_DIR MAIN_CLI_DIR BRANCH_CLI_DIR... 
# Runs the upstream PR bodies' reproduce command (2026-12-01) verbatim in the audiocpp-sandbox container: it builds
# SB_DIR/repro as a stand-in repo root (models/ symlink to the S2 q8_0 GGUF, assets/resources/b.wav and model_specs
# from AUDIOCPP_SRC, build-main/bin and build/bin holding the CLIs), writes the command to repro-cmd.sh and runs it
# once per branch CLI folder (under SB_DIR/bin), logging both sha256s to SB_DIR/results/repro.log.
set -u
sb=$1 main=$2; shift 2
src=${AUDIOCPP_SRC:?set AUDIOCPP_SRC to an audio.cpp checkout}
gguf=${S2_GGUF:-/data/share/folivox/engines/s2pro-native-q8/weights/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf}
libs=${CLI_LIBS:-/data/share/folivox/native/bin/v0.9.4-ubuntu-x64-cuda12.8:/opt/folivox/lib/python3.11/site-packages/nvidia/nccl/lib}
rp=$sb/repro LOG=$sb/results/repro.log
. "$(dirname "$0")/audiocpp_gpu_guard.sh"
mkdir -p "$rp/models/Fish-Audio-S2-Pro-GGUF" "$rp/assets/resources" "$rp/build-main/bin" "$rp/build/bin"
ln -sfn "$gguf" "$rp/models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf"
git -C "$src" show HEAD:assets/resources/b.wav > "$rp/assets/resources/b.wav"
rm -rf "$rp/model_specs"; git -C "$src" archive HEAD model_specs | tar -x -C "$rp"
cp "$sb/bin/$main/audiocpp_cli" "$rp/build-main/bin/"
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
  cp "$sb/bin/$b/audiocpp_cli" "$rp/build/bin/audiocpp_cli"; rm -f "$rp"/out-*.wav
  echo "REPRO $b $(date -u +%T)" >> "$LOG"
  docker exec -u 1000:1000 -w /sb/repro -e HOME=/sb/tmp -e LD_LIBRARY_PATH="$libs" audiocpp-sandbox bash /sb/repro/repro-cmd.sh > "$sb/results/repro-$b.out" 2>&1
  echo "rc=$?" >> "$LOG"; grep -E '^[0-9a-f]{64}' "$sb/results/repro-$b.out" >> "$LOG"
done
