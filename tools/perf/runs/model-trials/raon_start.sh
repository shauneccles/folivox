#!/usr/bin/env bash
# Raon-OpenTTS-1B trial server start (raon-trial image): fetch the weights from their official sources into
# ${RAON_WEIGHTS:-/w} if they are not there, then serve raon_server.py on ${RAON_PORT:-8080} (GET /readyz, POST /synth).
set -euo pipefail
W=${RAON_WEIGHTS:-/w}
mkdir -p "$W/vocoder"
if [ ! -s "$W/model_520000.pt" ]; then
  hf download KRAFTON/Raon-OpenTTS-1B config.yaml vocab.txt model_520000.pt \
    --revision 42dcf596fca22ecdec0a7555a3e2179ef7548971 --local-dir "$W"
fi
if [ ! -s "$W/vocoder/generator.ckpt" ]; then
  hf download speechbrain/tts-hifigan-libritts-16kHz generator.ckpt \
    --revision 4d32c6f19e7ff9316c5c56d7903d3d345ddcace4 --local-dir "$W/vocoder"
fi
(cd "$W" && sha256sum config.yaml vocab.txt model_520000.pt vocoder/generator.ckpt > SHA256SUMS && cat SHA256SUMS)
exec python /opt/trial/raon_server.py --weights "$W" --ckpt model_520000.pt --port "${RAON_PORT:-8080}"
