"""Must-hear words heard on their own (qa-word-check, 2026-12-01): each word's window, transcribed without a prompt.

A second look at the names of qa_word_bench.py's results: the window of every must-hear word (from the timestamped
pass, padded by PAD seconds) is transcribed alone, with no initial_prompt and so without the sentence around it,
which is what lets Whisper's language model write "Persephone" for a reader's "Persy-phone".

    python /w/scripts/perf/qa/qa_word_window.py --results /sb/runs/b1/results.json --out /sb/runs/b1/windows-alone.json
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_word_bench import WHISPER_GLOB, load  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pad", type=float, default=0.35)
    a = ap.parse_args()
    from faster_whisper import WhisperModel

    from folivox import gpu
    from folivox.qa.asr import FasterWhisper

    gpu.whisper_device()
    res = json.loads(Path(a.results).read_text(encoding="utf-8"))
    sets = sorted({t["set"] for t in res["takes"]})
    takes = {}
    for s in sets:
        for t in load(Path(s), "" if s.rstrip("/").endswith("qa") else "w:"):
            takes[t["id"]] = t
    model = WhisperModel(sorted(glob.glob(WHISPER_GLOB))[-1], device="cuda", compute_type="float16")
    fws = {}

    def fw(lang):
        if lang not in fws:
            f = FasterWhisper.__new__(FasterWhisper)
            super(FasterWhisper, f).__init__(lang)
            f._fw = model
            fws[lang] = f
        return fws[lang]

    first = next(iter(takes.values()))
    fw(first["lang"]).transcribe(first["audio"], first["sr"])  # warm-up
    out = {}
    for tid, wins in res["windows"].items():
        t = takes[tid]
        for w in wins:
            lo = max(0, int((w["start"] - a.pad) * t["sr"]))
            hi = min(len(t["audio"]), int((w["end"] + a.pad) * t["sr"]))
            t0 = time.perf_counter()
            hyp = fw(t["lang"]).transcribe(t["audio"][lo:hi], t["sr"]) if hi > lo else ""
            out.setdefault(tid, []).append({**w, "hyp": hyp, "s": round(time.perf_counter() - t0, 4)})
    Path(a.out).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"windows": sum(len(v) for v in out.values())}))


if __name__ == "__main__":
    main()
