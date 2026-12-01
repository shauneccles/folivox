#!/bin/sh
# counts nvidia-smi calls per bench run (controller, 2026-12-01: report them), then runs the real one
echo "$(date -u +%H:%M:%S) $*" >> "${NVSMI_LOG:-${NVSMI_COUNT_FILE:-/dev/null}}"
exec /usr/bin/nvidia-smi "$@"
