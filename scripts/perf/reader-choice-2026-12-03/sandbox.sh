#!/usr/bin/env bash
# Reader-choice walkthrough 2026-12-03 (from voxcpm2-2026-12-03/sandbox.sh, plus DRY=1: dry_cloud.py and its .pth mounted
# into site-packages, so the online reader is answered inside the container and never reaches a provider).
# VoxCPM2 2026-12-03 sandbox studio (from ship-2026-12-02/sandbox.sh): one GPU turn in a fresh container of IMAGE, never
# narrate-folivox-1 and never its volumes. OVERLAY (the voxcpm2 branch's src/folivox, web built into ui/app_static) replaces
# the image's package; the VoxCPM2 GGUF is mounted read-only where `folivox runtime install --model voxcpm2` puts it.
#   sandbox.sh IMAGE MODE [CMD...]
# MODE cli: runs CMD (a folivox command or a script) as 1000:1000; MODE studio: runs the image's own entrypoint and
# `folivox ui` on 127.0.0.1:18765 (the walkthrough). Either way inside `timeout -k 10 540`, after the dmesg check, the three GPU locks in
# order after the memory gate (commit-gate.sh --gpu); --memory (MEM, default 24g), --ulimit core=0, studio.slice.
# Data: $SBX/{data,work,audiobooks,secrets}, made by prep.py; the weights are read-only copies from
# BIG_SCRATCH/model-weights (mounted at the paths Folivox installs them to), Whisper as a Hugging Face cache snapshot.
# OVERLAY (optional): a folivox source tree mounted over the image's package (a trial variant). WSAMPLE (optional): a
# JSON path; wsample.py samples Windows GPU shared memory around the container and writes it there.
set -u
img=$1 mode=$2; shift 2
S=${BIG_SCRATCH:?the session scratch folder: commit-gate.sh, perf-gpu.lock, model-weights/, ship-sandbox/}
SBX=${SBX:-$S/vx-sandbox}
W=$S/model-weights
HERE=$(cd "$(dirname "$0")" && pwd)
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "dmesg unhealthy ($n), not running"; exit 3; }
SNAP=0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf
HUB=/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo
args=(--rm --name "rc-sb-$mode-$$" --gpus all --memory "${MEM:-16g}" --ulimit core=0 --cgroup-parent=studio.slice
  -e FOLIVOX_NATIVE_THREADS=12 -e HF_HUB_OFFLINE=1 -e FOLIVOX_UI_TOKEN_FILE=/run/secrets/folivox/ui-token
  -e FOLIVOX_UI_ALLOWED_HOSTS=localhost -e FOLIVOX_MOVED_OUTPUTS=/audiobooks/delivered -e PUID=1000 -e PGID=1000
  -v "$SBX/data:/data" -v "$SBX/work:/work" -v "$SBX/audiobooks:/audiobooks" -v "$SBX/secrets:/run/secrets/folivox:ro"
  -v "$W/fish-drama3/drama-3-backbone-8bit-experts-Q3_K_S.gguf:/data/share/folivox/engines/drama3-native-q3/weights/drama-3-backbone-8bit-experts-Q3_K_S.gguf:ro"
  -v "$W/s2pro-q8/fish-audio-s2-pro-q8_0.gguf:/data/share/folivox/engines/s2pro-native-q8/weights/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf:ro"
  -v "$W/cosyvoice3/cosyvoice3-q8_0.gguf:/data/share/folivox/native/models/CosyVoice3-GGUF/cosyvoice3-q8_0.gguf:ro"
  -v "$W/voxcpm2/voxcpm2-q8_0.gguf:/data/share/folivox/native/models/VoxCPM2-GGUF/voxcpm2-q8_0.gguf:ro"
  -v "$W/whisper-large-v3-turbo:$HUB/snapshots/$SNAP:ro"
  -v "$W/wav2vec2-xlsr-53-espeak-cv-ft:/data/cache/huggingface/hub/models--facebook--wav2vec2-xlsr-53-espeak-cv-ft/snapshots/2c733782da5604684829819a5eb744c193fe9398:ro"
  -v "$HERE:/ship:ro")
SP=/opt/folivox/lib/python3.11/site-packages
[ -n "${DRY:-}" ] && args+=(-v "$HERE/dry_cloud.py:$SP/dry_cloud.py:ro" -v "$HERE/zz_dry_cloud.pth:$SP/zz_dry_cloud.pth:ro")
[ -n "${OVERLAY:-}" ] && args+=(-v "$OVERLAY:/opt/folivox/lib/python3.11/site-packages/folivox:ro")
[ -n "${EXTRA_ENV:-}" ] && for e in $EXTRA_ENV; do args+=(-e "$e"); done
if [ "$mode" = studio ]; then
  args+=(-p "127.0.0.1:${PORT:-}:8765")  # no PORT: an ephemeral one (docker port names it); fixed ports failed to bind here
  run=(docker run "${args[@]}" "$img" timeout -k 10 540 folivox-entrypoint folivox ui)
else
  args+=(-u 1000:1000 -e HOME=/tmp --entrypoint "")
  run=(docker run "${args[@]}" "$img" timeout -k 10 540 "$@")
fi
[ -n "${WSAMPLE:-}" ] && run=(python3 "$HERE/wsample.py" "$WSAMPLE" -- "${run[@]}")
# the memory gate first in its --gpu mode (it waits for Windows commit under 85 % and never takes heavy.lock), then the three
# GPU locks: a turn holds no lock while it waits (2026-12-03: a turn once held am5-gpu.lock for 59 minutes behind a build)
exec "$S/commit-gate.sh" --gpu flock -w 7200 "$HOME/.local/state/homelab/am5-gpu.lock" \
  flock -w 7200 "$HOME/.cache/homelab-tests/hs-decide-gpu.lock" flock -w 7200 "$S/perf-gpu.lock" "${run[@]}"
