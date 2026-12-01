#!/bin/sh
# One GPU turn, run under the GPU locks (see ../README.md): health check (no dxg bridge failures in dmesg, one
# nvidia-smi), then batch.sh with the given arguments.
#   turn.sh HEADER_FILE "label src" ...
here=$(cd "$(dirname "$0")" && pwd)
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
[ "$n" = 0 ] || { echo "GPU-UNHEALTHY dmesg=$n"; exit 4; }
nvidia-smi --query-gpu=memory.used --format=csv,noheader >/dev/null 2>&1 || { echo "GPU-UNHEALTHY nvidia-smi"; exit 4; }
echo "turn start $(date -u +%H:%M:%S)"
sh "$here/batch.sh" "$@"
echo "turn end $(date -u +%H:%M:%S) rc=$?"
