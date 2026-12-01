#!/usr/bin/env python3
"""Fish S2 per-step kernel breakdown from an nsys sqlite export (perf hunt, 2026-12-01).

    python3 nsys_s2_steps.py REPORT.sqlite

The device-resident fast path (audio.cpp patches 0002-0003) runs one exact_topk_kernel per fast-AR codebook step, so
the kernels between two top-k launches are one fast step; a gap holding more than 1,000 kernels is a slow step plus
the next frame's first fast step. Prints the kernel mix of one fast step and one slow segment from the middle of the
trace (count and GPU time per kernel name; tiny copies and conversions split by grid size), and the device memcpys
inside the slow segment.
"""
import collections
import sqlite3
import sys


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(0 if sys.argv[1:2] in (["-h"], ["--help"]) else 2)
    db = sqlite3.connect(sys.argv[1])
    names = dict(db.execute("select id, value from StringIds"))
    rows = db.execute("select start, end, shortName, gridX*gridY*gridZ from CUPTI_ACTIVITY_KIND_KERNEL "
                      "order by start").fetchall()
    mem = db.execute("select start, end, bytes, copyKind from CUPTI_ACTIVITY_KIND_MEMCPY order by start").fetchall()
    topk = [i for i, r in enumerate(rows) if names[r[2]] == "exact_topk_kernel"]
    pairs = list(zip(topk, topk[1:]))
    slow = [p for p in pairs if p[1] - p[0] > 1000]
    fast = [p for p in pairs if p[1] - p[0] <= 1000]
    print(f"top-k launches {len(topk)}, slow segments {len(slow)}")
    for label, (a, b) in (("fast step", fast[len(fast) // 2]), ("slow step + 1 fast step", slow[len(slow) // 2])):
        seg = rows[a + 1:b]
        t0, t1 = rows[a][1], rows[b][0]
        count, time = collections.Counter(), collections.Counter()
        for s, e, n, grid in seg:
            key = names[n]
            if key in ("cpy_scalar_contiguous", "convert_unary"):
                key += f"[grid {grid}]"
            count[key] += 1
            time[key] += e - s
        print(f"{label}: kernels {len(seg)}, span {(t1 - t0) / 1e3:.1f} us, kernel time {sum(time.values()) / 1e3:.1f} us")
        for key, t in time.most_common(14):
            print(f"   {key:45s} n={count[key]:5d} {t / 1e3:9.1f} us")
        mcount, mtime = collections.Counter(), collections.Counter()
        for s, e, nbytes, kind in mem:
            if t0 <= s <= t1:
                mcount[(kind, nbytes)] += 1
                mtime[(kind, nbytes)] += e - s
        for (kind, nbytes), t in mtime.most_common(5):
            print(f"   memcpy kind={kind} bytes={nbytes} n={mcount[(kind, nbytes)]} {t / 1e3:.1f} us")


if __name__ == "__main__":
    main()
