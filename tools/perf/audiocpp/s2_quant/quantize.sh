#!/usr/bin/env bash
# Fish S2 Pro slow AR at Q6_K and Q4_K from the official q8_0 GGUF, with upstream's recipe
# (docs/proposals/fish_audio_quantization_recipe.md): only the 36 backbone layers are quantized; the fast AR, the
# embeddings, the final norms and the codec keep their type. A re-encode of a GGUF carries its embedded sidecars
# (config, tokenizer) itself, so the recipe's sidecar extraction step is not needed with this converter.
#   quantize.sh AUDIOCPP_GGUF Q8_0_GGUF OUT_DIR [q6_k q4_k]
set -euo pipefail
tool=$1 q8=$2 out=$3; shift 3
mkdir -p "$out"
for t in "${@:-q6_k q4_k}"; do
  for type in $t; do
    "$tool" --input "$q8" --output "$out/fish-audio-s2-pro-$type.gguf" --type "$type" \
      --keep-type 'model_weights/fast_*=orig' --keep-type 'model_weights/codebook_embeddings*=orig' \
      --keep-type 'model_weights/embeddings*=orig' --keep-type 'model_weights/norm*=orig' --keep-type 'codec_weights*=orig' \
      --family fish_audio --allow-missing-model-spec --overwrite
    sha256sum "$out/fish-audio-s2-pro-$type.gguf"
    ls -l "$out/fish-audio-s2-pro-$type.gguf"
  done
done
