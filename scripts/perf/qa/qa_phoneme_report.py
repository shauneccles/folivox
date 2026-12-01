"""Catches and false flags of the phoneme check, alone and with the text check, from qa_phoneme_eval.py's output.

    python scripts/perf/qa/qa_phoneme_report.py /sb/runs/phon/cuda.json --sets /bs/wordset,/bs/eval
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from qa_word_eval import judge, names_for  # noqa: E402

THRESHOLDS = (-0.75, -1.0, -1.25, -1.5, -1.75, -2.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--sets", required=True)
    ap.add_argument("--modes", default="window,narrow,whole,whole_narrow")
    ap.add_argument("--show", type=float, help="list the cases on each side of this threshold (window mode)")
    a = ap.parse_args()
    run = json.loads(Path(a.run).read_text("utf-8"))
    takes, names = {}, {}
    for root in a.sets.split(","):
        ts = json.loads((Path(root) / "takes.json").read_text("utf-8"))
        ns = names_for([{**t, "orig": t.get("orig", t["text"])} for t in ts]) if any("orig" in t for t in ts) \
            else names_for(ts)
        for t in ts:
            takes[t["id"]], names[t["id"]] = t, ns
    cases = run["cases"]
    text = {}
    for c in cases:
        t = takes[c["id"]]
        _sc, _rep, _must, v = judge(t, run["rows"][c["id"]]["hyp"], names[c["id"]])
        text[c["id"]] = {lvl: not v[lvl]["after"] for lvl in ("standard", "high")}
    bad = [c for c in cases if c["bad"]]
    good = [c for c in cases if not c["bad"]]

    def gop(c, mode):
        got = run["rows"][c["id"]].get(mode) or []
        return min((x["gop"] for x in got), default=0.0)

    for lvl in ("standard", "high"):
        print(f"text check alone ({lvl}): caught {sum(text[c['id']][lvl] for c in bad)}/{len(bad)}, "
              f"good failed {sum(text[c['id']][lvl] for c in good)}/{len(good)}")
    for mode in a.modes.split(","):
        if not any(mode in r for r in run["rows"].values()):
            continue
        print(f"\n{mode}: threshold | phoneme alone caught / good flagged | with text check standard | with high")
        for th in THRESHOLDS:
            ph = {c["id"]: gop(c, mode) < th for c in cases}
            cells = [f"{sum(ph[c['id']] for c in bad)}/{len(bad)} / {sum(ph[c['id']] for c in good)}/{len(good)}"]
            for lvl in ("standard", "high"):
                cells.append(f"{sum(ph[c['id']] or text[c['id']][lvl] for c in bad)}/{len(bad)} / "
                             f"{sum(ph[c['id']] or text[c['id']][lvl] for c in good)}/{len(good)}")
            print(f"  {th:5}: " + " | ".join(cells))
    if a.show is not None:
        for c in cases:
            g = gop(c, "window")
            print(f"{c['id']:<16} {'BAD ' if c['bad'] else 'good'} window {g:7.3f} narrow {gop(c, 'narrow'):7.3f} "
                  f"whole {gop(c, 'whole_narrow'):7.3f} {'FLAG' if g < a.show else ''} "
                  f"text-std {'F' if text[c['id']]['standard'] else '.'} high {'F' if text[c['id']]['high'] else '.'}")


if __name__ == "__main__":
    main()
