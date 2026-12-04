"""Spike tool (2026-12-01): it uses the spike's throwaway module, so it runs on branch pron-context-spike; its
results are in docs/superpowers/specs/2026-12-01-pronunciation-in-context-spike.md.

Stress-mark check (pronunciation in context spike, 2026-12-02): does CosyVoice 3 follow a respelling better with the
apostrophe after the stressed vowel (the studio's form today, "per-se'h-fuh-nee") or without any mark
("per-seh-fuh-nee")? 50 public-domain names (pron_stress_targets.json), two stock LibriVox voices, the carrier sentence
"Then {} came in.", each take scored by qa-word-check's phoneme scorer against the target phones (GOP, 0 = exactly the
target). The word as written is scored too, as a baseline. Resumable: a voice's names already in --out are skipped.

    python /w/tools/perf/pron/pron_stress_check.py run --voice en-wayne-cooke --out /sb/runs/stress.json --budget 480
    python /w/tools/perf/pron/pron_stress_check.py run --voice en-anna-simon --out /sb/runs/stress.json --budget 480
    python /w/tools/perf/pron/pron_stress_check.py report --out /sb/runs/stress.json

Nothing is played.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

FORMS = ("written", "apostrophe", "plain")


def run(a) -> None:
    import pron_tune_sim as S

    from folivox.text import pron_spike as P

    data = json.loads((HERE / "pron_stress_targets.json").read_text("utf-8"))
    out = Path(a.out)
    done = json.loads(out.read_text("utf-8")) if out.exists() else {}
    mine = done.setdefault(a.voice, {})
    todo = [n for n in data["names"] if n["word"] not in mine]
    print(json.dumps({"voice": a.voice, "todo": len(todo)}), flush=True)
    if not todo:
        return
    began = time.time()
    sp = S.Speaker("cosyvoice3", out.parent / "stress-work", voice=a.voice)
    sc = S.Scorer(data["carrier"], a.model, a.device)
    try:
        for item in todo:
            if time.time() - began > a.budget:
                print(json.dumps({"stopped": "budget"}), flush=True)
                break
            word, t = item["word"], P.parse_target(item["target"])
            row = {"target": item["target"], "syllables": len(t.syls)}
            for form in FORMS:
                how = None if form == "written" else t.respell(style=form)
                text = sp.text(data["carrier"], word, how)
                audio, sr = sp.say(text)
                row[form] = {"score": sc(audio, sr, t.phones), "text": text}
            mine[word] = row
            print(json.dumps({word: {f: row[f]["score"] for f in FORMS}}, ensure_ascii=False), flush=True)
            out.write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
    finally:
        out.write_text(json.dumps(done, indent=1, ensure_ascii=False), "utf-8")
        sp.stop()


def report(a) -> None:
    import numpy as np

    done = json.loads(Path(a.out).read_text("utf-8"))
    for voice, rows in done.items():
        multi = {w: r for w, r in rows.items() if r["syllables"] > 1}
        line = {"voice": voice, "names": len(rows), "multi_syllable": len(multi)}
        for f in FORMS:
            s = [r[f]["score"] for r in multi.values()]
            line[f] = {"pass_1.25": sum(x >= -1.25 for x in s), "pass_0.75": sum(x >= -0.75 for x in s),
                       "median": round(float(np.median(s)), 3)}
        a_b = [r["apostrophe"]["score"] - r["plain"]["score"] for r in multi.values()]
        line["apostrophe_better"] = sum(d > 0.1 for d in a_b)
        line["plain_better"] = sum(d < -0.1 for d in a_b)
        line["median_apostrophe_minus_plain"] = round(float(np.median(a_b)), 3)
        print(json.dumps(line))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("run", "report"))
    ap.add_argument("--voice", default="en-wayne-cooke")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="/m")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--budget", type=float, default=480)
    a = ap.parse_args()
    (run if a.mode == "run" else report)(a)


if __name__ == "__main__":
    main()
