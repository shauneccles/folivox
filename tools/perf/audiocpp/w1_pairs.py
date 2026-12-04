#!/usr/bin/env python3
"""Host side of a wave-1 timing pair (2026-12-02): run under the commit gate and the three GPU locks, it samples
Windows' GPU memory over SSH (phase1.WinSampler) while w1_pair.py runs both variants in one fresh container, then
writes each run's Windows shared/dedicated peaks into its result.json.

Usage: $BIG_SCRATCH/commit-gate.sh tools/perf/runs/gpu_turn.sh tools/perf/audiocpp/w1_pairs.py \
           w1-base-r1 w1-devsamp-r1:fish_drama3.device_sampling=true
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench"))
import phase1  # noqa: E402

RESULTS = Path(os.environ["BIG_SCRATCH"]) / "perf-sandbox" / "results"


def main():
    win = phase1.WinSampler(os.path.expanduser("~/.config/homelab/win-ssh.env"), max_s=900)
    win.start()
    try:
        rc = subprocess.run([str(HERE / "w1_turn.sh"), "pair", "/perf/audiocpp/w1_pair.py", *sys.argv[1:]],
                            env={**os.environ, "W1_INNER": "1"}).returncode
    finally:
        w = win.stop()
    series = w.get("series", [])
    for spec in sys.argv[1:]:
        label = spec.partition(":")[0]
        p = RESULTS / label / "result.json"
        if not p.exists():
            continue
        r = json.loads(p.read_text())
        t0 = min(x["t_ns"][0] for x in r["runs"]) / 1e9
        t1 = max(x["t_ns"][1] for x in r["runs"]) / 1e9
        local = lambda s: datetime.fromtimestamp(s).strftime("%H:%M:%S")  # noqa: E731 — series times are local
        a, b = local(t0 - 30), local(t1 + 1)  # from the server load (about 25 s before the first request)
        sel = [s for s in series if a <= s[0] <= b]
        r["windows"] = {"shared_peak_mb": max((s[1] for s in sel), default=None),
                        "shared_start_mb": sel[0][1] if sel else None,
                        "dedicated_peak_mb": max((s[2] for s in sel), default=None), "samples": len(sel), "series": sel}
        p.write_text(json.dumps(r, indent=1))
        print(f"{label}: windows shared {r['windows']['shared_start_mb']} -> {r['windows']['shared_peak_mb']} MB, "
              f"dedicated peak {r['windows']['dedicated_peak_mb']} MB", flush=True)
    sys.exit(rc)


if __name__ == "__main__":
    main()
