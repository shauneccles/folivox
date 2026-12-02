#!/usr/bin/env bash
set -u
out=$BIG_SCRATCH/audiocpp-src/probe-out/s2w2-turn; rm -rf "$out"; mkdir -p "$out"; chmod 777 "$out"
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "dmesg unhealthy ($n), not running"; exit 3; }
cat > "$out/inner.sh" <<'INNER'

M=/w/fish-audio-s2-pro-q8_0.gguf
TXT="The final render is ready for review. It took most of the night, but every chapter is in."
probe() { /b/s2-wave2/bin/$1-probe --model $M --voice-ref assets/resources/b.wav \
  --reference-text "Some call me nature. Others call me Mother Nature." --text "$TXT" \
  --seed 7 --backend cuda --threads 8 --out /out/probe-$1 > /out/probe-$1.log 2>&1; }
cli() { # variant name [extra args]
  v=$1; n=$2; shift 2
  s=$(date +%s%N)
  /b/s2-wave2/bin/$v-cli --task clon --family fish_audio --model $M --backend cuda --threads 8 \
    --voice-ref assets/resources/b.wav --reference-text "Some call me nature. Others call me Mother Nature." \
    --text "$TXT" --seed 7 --log-file /out/$n.log --out /out/$n.wav --out-format float32 --metrics "$@" > /out/$n.out 2>&1
  e=$(date +%s%N); echo "$n total_ms=$(( (e - s) / 1000000 ))" >> /out/walls.txt; }
for v in main pack disk; do probe $v; done
cli main m1; cli pack p1; cli pack p2; cli main m2
cli main n1; cli disk d1; cli disk d2; cli main n2
cli disk c1 --session-option fish_audio.reference_cache_dir=/out/cache
cli disk c2 --session-option fish_audio.reference_cache_dir=/out/cache
cli disk c3 --session-option fish_audio.reference_cache_dir=/out/cache
cli main s1 --mode streaming
cat /out/walls.txt

INNER
exec flock -w 7200 $HOME/.local/state/homelab/am5-gpu.lock flock -w 7200 $HOME/.cache/homelab-tests/hs-decide-gpu.lock \
  flock -w 7200 $BIG_SCRATCH/perf-gpu.lock \
  docker run --rm --memory 16g --ulimit core=0 --gpus all --entrypoint "" -u 1000:1000 -e HOME=/tmp -e TMPDIR=/tmp \
    -v $BIG_SCRATCH/audiocpp-src/w2a-upmain:/src:ro -v $BIG_SCRATCH/audiocpp-src/build:/b:ro -v $BIG_SCRATCH/model-weights/s2pro-q8:/w:ro -v "$out:/out" -w /src \
    local/audiocpp-build:12.8-2404 timeout -k 10 540 bash /out/inner.sh
