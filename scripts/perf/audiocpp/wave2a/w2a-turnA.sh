#!/usr/bin/env bash
# w2a-turnA: one locked GPU turn; the work has a hard limit inside the lock
set -u
out=$BIG_SCRATCH/audiocpp-src/probe-out/w2a-turnA; rm -rf "$out"; mkdir -p "$out"; chmod 777 "$out"
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "dmesg unhealthy ($n), not running"; exit 3; }
cat > "$out/inner.sh" <<'INNER'

M=/w/fish-audio-s2-pro-q8_0.gguf
probe() { /b/w2a-$1/bin/fish_codes_parity_probe --model $M --voice-ref assets/resources/b.wav \
  --reference-text "Some call me nature. Others call me Mother Nature." \
  --text "The final render is ready for review. It took most of the night, but every chapter is in." \
  --seed 7 --backend cuda --threads 8 --out /out/$1; }
cli() { # variant name [session options]
  v=$1; n=$2; shift 2
  /b/w2a-$v/bin/audiocpp_cli --task clon --family fish_audio --model /w --backend cuda --threads 8 \
    --voice-ref assets/resources/b.wav --reference-text "Some call me nature. Others call me Mother Nature." \
    --text "The final render is ready for review. It took most of the night, but every chapter is in." \
    --seed 7 --log-file /out/$n.log --out /out/$n.wav --out-format float32 "$@"; }

for v in win pack disk; do probe $v > /out/probe-$v.log 2>&1; tail -2 /out/probe-$v.log; done
cli disk nocache > /out/nocache.out 2>&1
cli disk cold --session-option fish_audio.reference_cache_dir=/out/cache > /out/cold.out 2>&1
cli disk warm --session-option fish_audio.reference_cache_dir=/out/cache > /out/warm.out 2>&1
ls -la /out/cache/fish_audio-reference | head
sha256sum /out/*.wav

INNER
exec flock -w 7200 $HOME/.local/state/homelab/am5-gpu.lock flock -w 7200 $HOME/.cache/homelab-tests/hs-decide-gpu.lock \
  flock -w 7200 $BIG_SCRATCH/perf-gpu.lock \
  docker run --rm --memory 16g --ulimit core=0 --gpus all --entrypoint "" -u 1000:1000 -e HOME=/tmp -e TMPDIR=/tmp \
    -v $BIG_SCRATCH/audiocpp-src/w2a-base:/src:ro -v $BIG_SCRATCH/audiocpp-src/build:/b:ro -v $BIG_SCRATCH/model-weights/s2pro-q8:/w:ro -v "$out:/out" -w /src \
    local/audiocpp-build:12.8-2404 timeout -k 10 540 bash /out/inner.sh
