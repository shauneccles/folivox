#!/usr/bin/env python3
"""Phase 1 (2026-12-01): Markdown tables from the bench results under $FOLIVOX_PERF_DIR/perf-sandbox/results.

    python3 scripts/perf/bench/phase1_report.py [--results DIR] [LABEL ...]
One row per variant: GPU memory used before the run, peak while it ran, Windows shared GPU memory growth, the median
(min-max) wall time of a pass over the fragment set, RTF, the warm clip, and the server's largest timed stages.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

STAGES = ("session.wall_ms", "cosyvoice3.ar.decode.total_ms", "cosyvoice3.flow.dit_ms",
          "fish_audio.ar.profile.step_graph_ms", "fish_audio.ar.profile.fast_graph_ms", "fish_audio.codec.decode_ms",
          "fish_drama3.backbone.decode_ms", "fish_drama3.backbone.prefill_ms", "fish_drama3.codec.decode_ms",
          "fish_drama3.tower.decode_ms")


def fmt(s):
    return f"{s['median']:.2f} ({s['min']:.2f}-{s['max']:.2f})" if s else ""


def row(r: dict) -> str:
    s = r["summary"]
    v = r.get("vram_peak_mib", {})
    w = r.get("windows", {})
    before = r.get("host_before", {}).get("gpu", "").split(",")[0]
    stages = s.get("server_ms_per_pass", {})
    top = sorted(((k, ms) for k, ms in stages.items() if k != "session.wall_ms"), key=lambda kv: -kv[1])[:3]
    qa = f"{s['qa_pass']:.0%}, {s['qa_s_per_fragment']['median']:.2f} s" if "qa_pass" in s else ""
    return (f"| {r['label']} | {before} | {v.get('requests', '')} | {w.get('shared_growth_mb', '')} | "
            f"{fmt(s['pass_wall_s'])} | {s['rtf']['median']:.3f} | {s['clip_wall_s']['median']:.2f} | "
            f"{r.get('load_s', '')} | {qa} | " + "; ".join(f"{k.split('.', 1)[1]} {ms / 1000:.1f} s" for k, ms in top)
            + " |")


HEAD = ("| Variant | GPU used before (MiB) | GPU peak (MiB) | Win shared growth (MB) | Pass wall s, median (min-max) | "
        "RTF | Clip s | Load s | QA pass, s/frag | Top server stages a pass |\n|---|---|---|---|---|---|---|---|---|---|")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=f"{os.environ.get('FOLIVOX_PERF_DIR') or os.environ.get('TALARIA_BIG_SCRATCH') or os.path.expanduser('~/.cache/folivox-perf')}/perf-sandbox/results")
    ap.add_argument("labels", nargs="*")
    a = ap.parse_args()
    root = Path(a.results)
    labels = a.labels or sorted(p.name for p in root.iterdir() if (p / "result.json").exists())
    print(HEAD)
    for label in labels:
        p = root / label / "result.json"
        if p.exists():
            r = json.loads(p.read_text())
            if "summary" in r:
                print(row(r))


if __name__ == "__main__":
    main()
