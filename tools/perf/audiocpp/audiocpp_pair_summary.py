"""Usage: python3 tools/perf/audiocpp/audiocpp_pair_summary.py RESULTS_DIR PREFIX BRANCH...   e.g. ... sb/results v3 a b c

Summarises audiocpp_s2_pair.sh logs (2026-12-01): for each branch X, the pairs RESULTS_DIR/pair-PREFIX-X<n>-*.log
(both orders), each pair's median pass for main and the branch, its change, the GPU memory and power the guard saw at
the start of the turn (other load), and the identity verdict; then the median over the pairs.
"""
import json
import re
import statistics
import sys
from pathlib import Path


def parse(log):
    text = log.read_text()
    start = re.search(r"START (\S+) gpu\(used MiB,sm,maxsm,temp,W\)=([^\n]*?) load", text)
    mib, w = (start.group(2).split(",")[i].strip() for i in (0, 4)) if start else ("?", "?")
    walls = {}
    for line in text.splitlines():
        if line.startswith("SUMMARY "):
            s = json.loads(line[8:])
            walls[s["label"]] = s["pass_wall_s"]["median"]
    verdict = "IDENTICAL" if "-> IDENTICAL" in text else ("DIFFERS" if "generate calls" in text else "no check")
    order = re.findall(r"RUN (\S+)", text)
    return start.group(1) if start else "?", mib, w, walls, verdict, order


def main():
    root, prefix, branches = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
    for x in branches:
        changes, mains, prs = [], [], []
        print(f"## {x}")
        for log in sorted(root.glob(f"pair-{prefix}-{x}[0-9]-*.log")):
            t, mib, w, walls, verdict, order = parse(log)
            m = next((v for k, v in walls.items() if k.endswith("-main")), None)
            p = next((v for k, v in walls.items() if k.endswith("-pr")), None)
            if m is None or p is None:
                print(f"{log.name}: incomplete"); continue
            ch = (p / m - 1) * 100
            changes.append(ch); mains.append(m); prs.append(p)
            first = "main first" if order and order[0].endswith("-main") else "branch first"
            print(f"{log.name}: {t} {first}: main {m:.2f} s, branch {p:.2f} s, {ch:+.1f}%; other load {mib} MiB {w} W; {verdict}")
        if changes:
            print(f"median of {len(changes)} pairs: main {statistics.median(mains):.2f} s, branch {statistics.median(prs):.2f} s,"
                  f" change {statistics.median(changes):+.1f}% (range {min(changes):+.1f} to {max(changes):+.1f})")


if __name__ == "__main__":
    main()
