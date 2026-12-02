#!/usr/bin/env bash
# Samples rerun (2026-12-02): trials-audiocpp's results came back through the job log with ~1/4 of the lines lost
# (get_logs pages at one-second resolution), so the m4a samples of four models were cut off. Re-render the chapter's
# first fragments (same seeds) for those models and voices, and keep the first 60 s as m4a. Results are fetched by run_exec.
set -uo pipefail
W=/data/weights
cc=$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader | head -1)
case $cc in 8.0|8.6|8.9) ;; *) echo "UNSUPPORTED compute capability $cc: the image is built for sm_80/86/89"; exit 3 ;; esac
sed -e '/mw\/drama3/d' -e '/mw\/cosyvoice3/d' -e '/mw\/s2pro-q8/d' -e '/mw\/campplus/d' /workflow/box_fetch.sh > /workflow/fetch_some.sh
bash /workflow/fetch_some.sh "$W" || { echo FETCH-FAILED; sleep 1800; exit 1; }
export TRIAL_MT=$W/mt TRIAL_MW=$W/mw TRIAL_INPUTS=/workflow/inputs HF_HUB_OFFLINE=1 FOLIVOX_NATIVE_THREADS=12
mkdir -p /data/out /data/samples
for m in lure qwen3-1.7b voxcpm2 zonos3; do for v in en-peter-yearsley en-anna-simon; do
  "$PY" /workflow/trial.py --model $m --voice $v --start 0 --end 7 --budget 1e9 --out /data/out/$m/$v > /data/out/$m-$v.log 2>&1 || echo "FAILED $m $v"
  "$PY" - "$m" "$v" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, "/workflow")
import analyze, soundfile as sf
m, v = sys.argv[1], sys.argv[2]
d = Path("/data/out") / m / v
rows = sorted((json.loads(l) for l in open(d / "rows.jsonl")), key=lambda r: r["index"])
frags = {f["id"]: f for f in json.load(open("/workflow/inputs/fragments.json"))["fragments"]}
audio, sr = analyze.chapter_audio(d, rows, frags)
sf.write(str(d / "start.wav"), audio, sr, subtype="PCM_16")
analyze.m4a(d / "start.wav", Path("/data/samples") / m / f"{v}-first-60s.m4a", 0, 60)
print("SAMPLE", m, v, round(len(audio) / sr, 1), "s")
PY
done; done
echo SAMPLES-DONE
sleep 1800
