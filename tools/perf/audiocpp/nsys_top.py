#!/usr/bin/env python3
"""Phase 1, experiment e (2026-12-01): top kernels and GPU idle gaps of one request from an nsys sqlite export.

    python3 nsys_top.py REPORT.sqlite RESULT.json [--fragment f01] [--bytes-per-step NAME=BYTES ...] [--top 10]

RESULT.json is the bench_native.py result of the profiled run; its row for --fragment gives the request's wall-clock
window (t_ns), which is mapped onto the trace through the session's UTC start. Prints, for that window: GPU busy and
idle time, the gap histogram, the top kernels by total time, and memcpy totals. --bytes-per-step gives the bytes one
decode step reads (e.g. S2 slow AR weights) to turn a kernel class's time per step into achieved bandwidth.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sqlite")
    ap.add_argument("result")
    ap.add_argument("--fragment", default="f01")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--json")
    a = ap.parse_args()
    res = json.load(open(a.result))
    row = next(r for r in res["runs"] if r["id"] == a.fragment)
    db = sqlite3.connect(a.sqlite)
    start_utc = db.execute("select utcEpochNs from TARGET_INFO_SESSION_START_TIME").fetchone()[0]
    w0, w1 = row["t_ns"][0] - start_utc, row["t_ns"][1] - start_utc
    names = dict(db.execute("select id, value from StringIds"))
    kern = db.execute("select start, end, shortName, demangledName, gridX*gridY*gridZ, blockX*blockY*blockZ "
                      "from CUPTI_ACTIVITY_KIND_KERNEL where start >= ? and end <= ? order by start", (w0, w1)).fetchall()
    try:
        mem = db.execute("select start, end, bytes, copyKind from CUPTI_ACTIVITY_KIND_MEMCPY where start >= ? and "
                         "end <= ? order by start", (w0, w1)).fetchall()
    except sqlite3.OperationalError:
        mem = []
    ivals = sorted([(s, e) for s, e, *_ in kern] + [(s, e) for s, e, *_ in mem])
    busy, gaps, cur_s, cur_e = 0, [], None, None
    first = ivals[0][0] if ivals else w0
    for s, e in ivals:
        if cur_e is None:
            cur_s, cur_e = s, e
        elif s <= cur_e:
            cur_e = max(cur_e, e)
        else:
            busy += cur_e - cur_s
            gaps.append(s - cur_e)
            cur_s, cur_e = s, e
    if cur_e is not None:
        busy += cur_e - cur_s
    window = w1 - w0
    lead = first - w0
    tail = w1 - (cur_e or w1)
    by = defaultdict(lambda: [0, 0])
    for s, e, sn, dn, grid, block in kern:
        k = names.get(sn, str(sn))
        by[k][0] += e - s
        by[k][1] += 1
    ktot = sum(v[0] for v in by.values())
    top = sorted(by.items(), key=lambda kv: -kv[1][0])[:a.top]
    hist = {"<10us": 0, "10-100us": 0, "100us-1ms": 0, "1-10ms": 0, ">=10ms": 0}
    hist_t = dict.fromkeys(hist, 0)
    for g in gaps:
        k = ("<10us" if g < 1e4 else "10-100us" if g < 1e5 else "100us-1ms" if g < 1e6 else "1-10ms" if g < 1e7
             else ">=10ms")
        hist[k] += 1
        hist_t[k] += g
    memk = defaultdict(lambda: [0, 0, 0])
    for s, e, b, kind in mem:
        m = memk[{1: "HtoD", 2: "DtoH", 8: "DtoD"}.get(kind, str(kind))]
        m[0] += 1
        m[1] += b
        m[2] += e - s
    out = {"label": res["label"], "fragment": a.fragment, "window_ms": window / 1e6, "kernels": len(kern),
           "kernel_ms": ktot / 1e6, "gpu_busy_ms": busy / 1e6, "gpu_idle_ms": (window - busy) / 1e6,
           "idle_share": round(1 - busy / window, 3), "lead_ms": lead / 1e6, "tail_ms": tail / 1e6,
           "gaps": {k: {"count": hist[k], "ms": round(hist_t[k] / 1e6, 1)} for k in hist},
           "top": [{"kernel": k, "ms": round(v[0] / 1e6, 1), "share": round(v[0] / ktot, 3), "count": v[1],
                    "avg_us": round(v[0] / v[1] / 1e3, 1)} for k, v in top],
           "memcpy": {k: {"count": v[0], "MB": round(v[1] / 1e6, 1), "ms": round(v[2] / 1e6, 1)}
                      for k, v in memk.items()}}
    if a.json:
        json.dump(out, open(a.json, "w"), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
