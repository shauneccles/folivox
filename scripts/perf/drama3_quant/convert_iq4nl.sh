#!/usr/bin/env bash
# Drama 3 with IQ4_NL routed experts from Fish Audio's official checkpoint, by upstream's recipe
# (tools/gguf/fish_drama3_convert.py at the server's commit): the FP8 experts are exported to an FP16 GGUF, then
# audiocpp_gguf quantizes it to the "8bit" profile of Jmica/Drama-3-GGUF (dense backbone, routers, embedding and head
# Q8_0; audio tower as exported; codec F16 with folded weight norms) with IQ4_NL experts. The script offers q2_k..q8_0
# for the experts; this copy adds iq4_nl to that list and changes nothing else.
#   convert_iq4nl.sh CHECKPOINT_DIR OUT.gguf WORK_DIR      (env: GGUF_TOOL, CONVERT_PY, AUDIOCPP_BIN)
set -euo pipefail
ckpt=$1 out=$2 work=$3
bin=${AUDIOCPP_BIN:-/opt/audiocpp/bin}
tool=${GGUF_TOOL:-$bin/audiocpp_gguf} py=${CONVERT_PY:-/opt/convert/bin/python}
mkdir -p "$work/conv/tools/gguf"
ln -sfn "$bin/model_specs" "$work/conv/model_specs"  # the script reads model_specs/ two folders above itself
src="$bin/gguf/fish_drama3_convert.py"
dst="$work/conv/tools/gguf/fish_drama3_convert.py"
old='choices=("q2_k", "q3_k", "q4_k", "q5_k", "q6_k", "q8_0"), default="q4_k"'
[ "$(grep -cF "$old" "$src")" = 1 ] || { echo "the expert-type choices changed in $src" >&2; exit 2; }
sed 's/choices=("q2_k", "q3_k", "q4_k", "q5_k", "q6_k", "q8_0"), default="q4_k"/choices=("q2_k", "q3_k", "q4_k", "q5_k", "q6_k", "q8_0", "iq4_nl"), default="q4_k"/' "$src" > "$dst"
diff "$src" "$dst" || true
sha256sum "$src" "$dst"
rm -f "$work/fp16.gguf"
start=$(date +%s)
"$py" "$dst" --checkpoint "$ckpt" --output "$work/fp16.gguf" --quantized-output "$out" --gguf-tool "$tool" \
  --expert-type iq4_nl --threads "$(nproc)"
echo "convert: $(( $(date +%s) - start )) s"
rm -f "$work/fp16.gguf"
"$tool" --inspect "$out" | grep -E 'experts|type' | sort | uniq -c | sort -rn | head -20 || true
sha256sum "$out"
ls -l "$out"
