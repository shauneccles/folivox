# Usage: LOG=file; . scripts/perf/audiocpp/audiocpp_gpu_guard.sh   (sourced by audiocpp_s2_pair.sh and audiocpp_cli_repro.sh)
# GPU turn guards (2026-12-01): dmesg GPU-health count must be 0 (exit 98), no hs-decide container on either Docker
# daemon (exit 97), and one nvidia-smi query, no polling: defer (exit 99) when the card already holds more than
# PAIR_MAX_MIB (default 1500) or draws more than PAIR_MAX_W (default 80) W. Sets GPU_START to that query's line.
n=$(dmesg | grep -c -E 'create_process failed|did not find packet|iospace_region failed')
if [ "$n" != 0 ]; then echo "GPU-HEALTH-FAIL dmesg=$n $(date -u +%T)" >> "$LOG"; exit 98; fi
h=$( (docker ps --format '{{.Names}} {{.Image}}'; docker -H unix:///run/docker-test.sock ps --format '{{.Names}} {{.Image}}' 2>/dev/null) | grep -c hs-decide)
if [ "$h" != 0 ]; then echo "DEFER-HSDECIDE $(date -u +%T) running=$h" >> "$LOG"; exit 97; fi
GPU_START=$(nvidia-smi --query-gpu=memory.used,clocks.sm,clocks.max.sm,temperature.gpu,power.draw --format=csv,noheader,nounits) || { echo "NVSMI-FAIL" >> "$LOG"; exit 98; }
m=$(echo "$GPU_START" | cut -d, -f1 | tr -d ' '); w=$(echo "$GPU_START" | cut -d, -f5 | tr -d ' ' | cut -d. -f1)
case "$m" in [0-9]*) ;; *) m=99999;; esac; case "$w" in [0-9]*) ;; *) w=999;; esac
if [ "$m" -gt "${PAIR_MAX_MIB:-1500}" ] || [ "$w" -gt "${PAIR_MAX_W:-80}" ]; then echo "DEFER-OUTSIDE-LOAD $(date -u +%T) gpu=$GPU_START" >> "$LOG"; exit 99; fi
echo "START $(date -u +%T) gpu(used MiB,sm,maxsm,temp,W)=$GPU_START load=$(cut -d' ' -f1-3 /proc/loadavg)" >> "$LOG"
