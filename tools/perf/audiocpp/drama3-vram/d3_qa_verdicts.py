"""Drama 3 VRAM line A (2026-12-04): does the QA give the same verdict with Whisper on the CPU (int8, as the branch
loads it beside Drama 3) as on the card (int8_float16, as the studio ships it)? Every kept take of the d3_qa.py renders
is transcribed by both, on the same audio, and scored at the render's level (standard); the transcripts and the
pass/fail verdicts are compared. Container side, on the card with nothing else loaded.

Usage: /opt/folivox/bin/python -u /perf/audiocpp/drama3-vram/d3_qa_verdicts.py --out /sb/results/d3v-qa/verdicts.json \
           /sb/results/d3v-qa/t1 /sb/results/d3v-qa/t2 ...
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch  # noqa: F401 — the CUDA libraries faster-whisper needs, as a render's process has them

WHISPER = "/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/local"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--cpu-threads", type=int, default=4)
    ap.add_argument("--cpu-only", action="store_true",
                    help="no card: the card's transcript is the one the render recorded, so only renders whose QA ran on "
                         "the card (mode gpu) are compared")
    ap.add_argument("dirs", nargs="+")
    a = ap.parse_args()
    from folivox.pipeline import QA_LEVELS
    from folivox.qa import score, threshold_for
    from folivox.qa.asr import FasterWhisper

    models = {} if a.cpu_only else {"cuda": FasterWhisper("en", model=WHISPER, device="cuda")}
    models |= {"cpu": FasterWhisper("en", model=WHISPER, device="cpu", cpu_threads=a.cpu_threads)
              if "cpu_threads" in FasterWhisper.__init__.__code__.co_varnames
              else FasterWhisper("en", model=WHISPER, device="cpu")}
    rows = []
    for d in a.dirs:
        for p in sorted(Path(d).glob("*/result.json")):
            r = json.loads(p.read_text())
            if a.cpu_only and r.get("mode") != "gpu":
                continue
            for t in r.get("takes", []):
                audio, sr = sf.read(t["audio"], dtype="float32", always_2d=True)
                audio = audio.mean(axis=1)
                dur = len(audio) / sr
                row = {"render": f"{Path(d).name}/{r['config']}", "key": t["key"][:12], "chars": t["chars"],
                       "duration_s": round(dur, 2), "render_asr": t["asr"]}
                lim = threshold_for(t["source"], QA_LEVELS["standard"], "en")
                if a.cpu_only:  # the render's own int8_float16 transcript of this audio
                    sc = score(t["source"], t["asr"], dur, "en", "standard", ())
                    row["cuda"] = {"text": t["asr"], "score": round(sc, 4), "pass": sc <= lim, "s": t.get("qa_s")}
                for dev, m in models.items():
                    t0 = time.time()
                    hyp = m.transcribe(audio, sr)
                    sc = score(t["source"], hyp, dur, "en", "standard", ())
                    row[dev] = {"text": hyp, "score": round(sc, 4), "pass": sc <= lim, "s": round(time.time() - t0, 2)}
                row["same_text"] = row["cuda"]["text"] == row["cpu"]["text"]
                row["same_verdict"] = row["cuda"]["pass"] == row["cpu"]["pass"]
                rows.append(row)
                print(json.dumps({k: v for k, v in row.items() if k != "render_asr"}), flush=True)
    Path(a.out).write_text(json.dumps(rows, indent=1))
    print(json.dumps({"takes": len(rows), "same_text": sum(r["same_text"] for r in rows),
                      "same_verdict": sum(r["same_verdict"] for r in rows)}), flush=True)


if __name__ == "__main__":
    main()
