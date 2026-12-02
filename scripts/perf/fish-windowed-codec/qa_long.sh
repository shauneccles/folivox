#!/usr/bin/env bash
# Whisper QA (CPU, int8) of the long outputs; c2's audio is bit-identical to c1's, so c1 stands for both.
set -euo pipefail
O=${WC_OUT:?}; SD=$(cd "$(dirname "$0")" && pwd)
export WC_WHISPER=${WC_WEIGHTS:?}/whisper-large-v3-turbo
R="uv run --no-project --python 3.12 --with faster-whisper --with soundfile --with numpy --with scipy python $SD/qa.py"
$R asr $SD/inputs/frag600x3.txt $O/s2long-a/s2-long-base-a/output.wav $O/s2long-a/s2-long-c1-a/output.wav > $O/qa-s2long.json
$R asr $SD/inputs/frag600.txt $O/d3-a/d3-base-a.wav $O/d3-a/d3-c1-a.wav > $O/qa-d3.json
echo QA_OK
