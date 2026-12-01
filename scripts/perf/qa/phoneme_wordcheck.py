"""Two-stage verdicts for misread names: the qa-word-check verdict at high OR the phoneme check (qa-asr-bench).

Inputs: phoneme_check.py output over the eval set and qa-word-check's word set (/sb/sets/eval,/sb/sets/wordset), and
qa-word-check's scripts/perf/qa/qa_word_eval.py --json over its bench transcripts (word-set ids carry a "w:" prefix there).
Prints, per GOP threshold, misread names caught and matching good takes failed: word check alone, phoneme check
alone, and either.

    python phoneme_wordcheck.py --phon /sb/qa/phon-wordset-xlsr.json --verdicts /sb/wc-eval/verdicts.json
"""
from __future__ import annotations

import argparse
import json


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phon", required=True)
    ap.add_argument("--verdicts", required=True)
    ap.add_argument("--thresholds", default="-0.75,-1,-1.25,-1.5,-2")
    a = ap.parse_args()
    rows = json.load(open(a.phon, encoding="utf-8"))["rows"]
    v = {d["id"]: d for d in json.load(open(a.verdicts, encoding="utf-8"))}

    def wc_fail(r):
        return not v[("w:" if r["set"] == "wordset" else "") + r["id"]]["v"]["high"]["after"]

    bad = [r for r in rows if r["bad"]]
    good = [r for r in rows if not r["bad"]]
    print(f"misread names {len(bad)}, matching good takes {len(good)}")
    print(f"word check alone (high): caught {sum(map(wc_fail, bad))}/{len(bad)}, "
          f"good failed {sum(map(wc_fail, good))}/{len(good)}")
    for th in map(float, a.thresholds.split(",")):
        ph = lambda r, th=th: r["gop"] < th  # noqa: E731
        either = lambda r, ph=ph: ph(r) or wc_fail(r)  # noqa: E731
        missed = [r for r in bad if not wc_fail(r)]
        print(f"GOP < {th:5}: phoneme alone {sum(map(ph, bad))}/{len(bad)} caught, {sum(map(ph, good))}/{len(good)} "
              f"good failed | either {sum(map(either, bad))}/{len(bad)} caught, {sum(map(either, good))}/{len(good)} "
              f"good failed | of the {len(missed)} the word check misses, {sum(map(ph, missed))} caught")


if __name__ == "__main__":
    main()
