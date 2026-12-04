#!/usr/bin/env bash
# Usage: full_suite.sh OUT [VARIANT...]   (default: every variant in /opt/audiocpp/variants.tsv; the first is the reference, main)
# The cloud full test (perf hunt, 2026-12-02), one box, every variant. Each step has its own log (OUT/steps/STEP.log) and a done
# marker (OUT/steps/STEP.done), so running this again on the same box skips what is done and the pull and the weights are paid once.
#   gpu       the card, driver and idle state (nvidia-smi before anything runs)
#   weights   fetch_weights.sh (Fish S2 q8_0, 6.3 GB, sha256-checked)
#   f-V       s2_pair.sh: main then V (BENCH_ARGS), then V's takes against main's (codes if both dump them, else WAV sha256)
#   repro     cli_repro.sh: upstream's reproduce command, main's CLI against each V's
#   bucket    s2_bucket_check.py (from the s2-batching branch, sent as an inline file to /workflow) run + summary on main,
#             fish-s2-bucketed-attn, abc-merge and fish-s2-bucketed-attn-on-patches: the short/long/short repro, when present
#   r-V       s2_pair.sh the other way round: V then main
#   xN-V      more pairs, alternating order, while SUITE_BUDGET_S (default 5400 s from the first start) leaves room for one more
#   summary   suite_summary.py: per variant the pass time against main's in the same pair, and the identity verdicts
# A failed step prints "FAILED <step>", sends the results so far through the log, and keeps the box up for KEEPALIVE_S (default
# 2700 s) so it can be examined over SSH: touch OUT/CONTINUE to run the remaining steps again in this same process (after a fix),
# or OUT/STOP to end at once. The box is never left waiting past KEEPALIVE_S.
set -u
out=$1; shift
here=$(cd "$(dirname "$0")" && pwd)
root=${AUDIOCPP_ROOT:-/opt/audiocpp}
args=(${BENCH_ARGS:---max-fragments 6 --repeats 2})
budget=${SUITE_BUDGET_S:-5400}
mkdir -p "$out/steps" "$out/pairs"
[ -f "$out/steps/started" ] || date +%s > "$out/steps/started"
t0=$(cat "$out/steps/started")
if [ $# -gt 0 ]; then vars=("$@"); else mapfile -t vars < <(awk '!/^#/ && NF {print $1}' "$root/variants.tsv"); fi
ref=${vars[0]} others=("${vars[@]:1}")
SUITE_LOG=$out/suite.log
say() { echo "$(date -u +%T) $*" | tee -a "$SUITE_LOG"; }
last_pair_s=0

step() {  # step NAME command...: skip if done; on failure, FAILED and keep the box up
  local name=$1; shift
  [ -f "$out/steps/$name.done" ] && { say "skip $name (done)"; return 0; }
  say "STEP $name"
  local s=$(date +%s)
  "$@" > "$out/steps/$name.log" 2>&1
  local rc=$?
  if [ $rc = 0 ]; then
    touch "$out/steps/$name.done"; say "ok $name $(( $(date +%s) - s )) s"; return 0
  fi
  say "FAILED $name rc=$rc after $(( $(date +%s) - s )) s (log $out/steps/$name.log)"
  tail -n 40 "$out/steps/$name.log"
  python3 "$here/bundle_results.py" "$out"
  hold "$name"
}

hold() {  # keep the box up for SSH until CONTINUE, STOP or KEEPALIVE_S
  local name=$1 end=$(( $(date +%s) + ${KEEPALIVE_S:-2700} ))
  rm -f "$out/CONTINUE" "$out/STOP"
  say "HOLDING after FAILED $1 for up to ${KEEPALIVE_S:-2700} s: touch $out/CONTINUE to go on, $out/STOP to end"
  while [ "$(date +%s)" -lt $end ]; do
    [ -f "$out/STOP" ] && { say "STOP requested"; exit 1; }
    [ -f "$out/CONTINUE" ] && { say "CONTINUE requested: running the remaining steps"; exec "$0" "$out" "${vars[@]}"; }
    sleep 15
  done
  say "keep-alive over after FAILED $name"; exit 1
}

pair() {  # pair NAME FIRST_LABEL FIRST_VARIANT SECOND_LABEL SECOND_VARIANT
  local s=$(date +%s)
  step "$1" "$here/s2_pair.sh" "$out/pairs" "$2" "$3" "$4" "$5" "${args[@]}"
  last_pair_s=$(( $(date +%s) - s ))
}

gpu_state() {
  nvidia-smi
  nvidia-smi --query-gpu=name,compute_cap,memory.total,memory.used,driver_version,clocks.max.sm,clocks.sm,power.limit,power.draw,temperature.gpu,pstate --format=csv
  nvidia-smi -q -d PERFORMANCE,CLOCK
  echo "cpu: $(nproc) x $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2-)"; free -g; df -h /workflow /models 2>/dev/null
  cat "$root/variants.tsv"
}

bucket() {
  local bk=$out/bk-bins; mkdir -p "$bk"
  ln -sfn "$root/$ref/bin" "$bk/main"
  ln -sfn "$root/fish-s2-bucketed-attn/bin" "$bk/bk-main"
  ln -sfn "$root/abc-merge/bin" "$bk/abc"
  ln -sfn "$root/fish-s2-bucketed-attn-on-patches/bin" "$bk/abc-bk"
  python3 /workflow/s2_bucket_check.py run --bin-root "$bk" --variants main,bk-main,abc,abc-bk \
    --model "${S2_GGUF:-/models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf}" \
    --voice "$root/assets/resources/b.wav" --out "$out/bucket" &&
  python3 /workflow/s2_bucket_check.py summary "$out/bucket" > "$out/bucket/summary.json"
}

say "suite: reference $ref, variants ${others[*]}, bench ${args[*]}, budget $budget s"
step gpu gpu_state
step weights "$here/fetch_weights.sh"
for v in "${others[@]}"; do pair "f-$v" "f-$v-ref" "$ref" "f-$v" "$v"; done
step repro "$here/cli_repro.sh" "$out/repro-run" "$ref" "${others[@]}"
if [ -f /workflow/s2_bucket_check.py ] && [ -d "$root/fish-s2-bucketed-attn" ]; then step bucket bucket; else say "skip bucket (no s2_bucket_check.py or no bucketed variant)"; fi
for v in "${others[@]}"; do pair "r-$v" "r-$v" "$v" "r-$v-ref" "$ref"; done
n=1
while :; do
  for v in "${others[@]}"; do
    left=$(( budget - ($(date +%s) - t0) ))
    if [ "$left" -lt $(( last_pair_s + 60 )) ]; then say "budget: $left s left, last pair $last_pair_s s: no more pairs"; break 2; fi
    if [ $((n % 2)) = 1 ]; then pair "x$n-$v" "x$n-$v-ref" "$ref" "x$n-$v" "$v"; else pair "x$n-$v" "x$n-$v" "$v" "x$n-$v-ref" "$ref"; fi
  done
  n=$((n + 1))
done
step summary python3 "$here/suite_summary.py" "$out"
cat "$out/summary.txt" 2>/dev/null
say "SUITE DONE in $(( $(date +%s) - t0 )) s"
python3 "$here/bundle_results.py" "$out"
