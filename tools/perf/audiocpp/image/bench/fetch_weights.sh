#!/usr/bin/env bash
# Usage: fetch_weights.sh [DEST]   (default $S2_GGUF, else /models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf)
# Fish Audio S2 Pro, native GGUF q8_0 (6.3 GB), from its public Hugging Face repository audio-cpp/audio.cpp-gguf at the revision
# Folivox's catalog pins (src/folivox/tts/catalog.json, build s2pro-native-q8), checked against the catalog's sha256. No token: the
# repository is not gated. Under the Fish Audio Research License: personal and research use only. Not baked into the image.
set -euo pipefail
dest=${1:-${S2_GGUF:-/models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf}}
rev=f861648c0c1f4da9f18e9a0ce5e217b0679bb2f5
sum=4ffc169447b7a26df8bf49e8637adb4000bfa763a22c018b6c03968564259d0b
url=https://huggingface.co/audio-cpp/audio.cpp-gguf/resolve/$rev/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf
if [ -f "$dest" ] && echo "$sum  $dest" | sha256sum -c --status; then echo "weights: $dest already there"; exit 0; fi
mkdir -p "$(dirname "$dest")"
t0=$(date +%s)
curl -fL --retry 5 --retry-delay 5 --retry-all-errors -C - -o "$dest.part" "$url"
echo "$sum  $dest.part" | sha256sum -c --quiet
mv "$dest.part" "$dest"
echo "weights: $dest, $(( $(date +%s) - t0 )) s"
