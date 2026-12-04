#!/usr/bin/env bash
# Usage: commit-gate.sh flock (the three GPU locks) tools/perf/audiocpp/fast_ar_chain/probe_runs.sh OUT_DIR NAME:BUILD_DIR...
# Runs the #1501 parity probe (tests/fish_audio/fish_codes_parity_probe) for each build, in the given order, in a
# throwaway container of the production image (homelab/folivox:fork: its glibc is the one the studio's server uses),
# in studio.slice, with the public README assets (assets/resources/b.wav and its transcript), seed 7, CUDA, and two
# texts: the README sentence and tools/perf/audiocpp/fast_ar_chain/long_text.txt (5 chunks at the default chunk size).
# Needs FAC_ROOT (weights at $FAC_ROOT/model-weights/s2pro-q8/fish-audio-s2-pro-q8_0.gguf, CUDA libraries under
# $FAC_ROOT/fast-ar-chain/libs) and FAC_SRC (an audio.cpp checkout for the assets). Checks dmesg and that no hs-decide
# container is up first. Each probe runs under timeout -k 10 540 inside its container, so it ends before the locks
# drop. Writes OUT_DIR/NAME-{short,long}/ and OUT_DIR/probe.log. FAC_TEXTS="long" runs only the long text;
# FAC_TIMING=1 adds --timing-log (a measurement-only probe flag) and writes OUT_DIR/NAME-TEXT-t/ and NAME-TEXT-t.timing.
set -u
out=$1; shift
here=$(cd "$(dirname "$0")" && pwd)
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
mkdir -p "$out"
if [ "$n" != 0 ]; then echo "GPU-HEALTH-FAIL dmesg=$n" >> "$out/probe.log"; exit 98; fi
if docker ps --format '{{.Names}}' | grep -q hs-decide; then echo "GUARD-FAIL hs-decide container up" >> "$out/probe.log"; exit 97; fi
for spec in "$@"; do
  name=${spec%%:*} build=${spec#*:}
  tsuf=; [ "${FAC_TIMING:-0}" = 1 ] && tsuf=-t
  for text in ${FAC_TEXTS:-short long}; do
    if [ $text = short ]; then targ=(--text "The final render is ready for review. It took most of the night, but every chapter is in."); else targ=(--text-file /texts/long_text.txt); fi
    run="$name-$text$tsuf"; [ -n "$tsuf" ] && targ+=(--timing-log "/out/$run.timing")
    echo "RUN $run $(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)" >> "$out/probe.log"
    docker run --rm --ulimit core=0 --memory 16g --gpus all --cgroup-parent=studio.slice -u "$(id -u):$(id -g)" \
      -e NVIDIA_DRIVER_CAPABILITIES=compute,utility -e LD_LIBRARY_PATH=/libs \
      -v "$build:/build:ro" -v "$FAC_ROOT/fast-ar-chain/libs:/libs:ro" -v "$FAC_ROOT/model-weights/s2pro-q8:/models:ro" \
      -v "$FAC_SRC/assets:/assets:ro" -v "$FAC_SRC/model_specs:/model_specs:ro" -w / -v "$here:/texts:ro" -v "$out:/out" --entrypoint timeout \
      homelab/folivox:fork -k 10 540 /build/bin/fish_codes_parity_probe --model /models/fish-audio-s2-pro-q8_0.gguf \
      --voice-ref /assets/resources/b.wav --reference-text "Some call me nature. Others call me Mother Nature." \
      "${targ[@]}" --seed 7 --backend cuda --threads 8 --out "/out/$run" >> "$out/probe.log" 2>&1
    echo "done $run rc=$? $(date -u +%T)" >> "$out/probe.log"
  done
done
