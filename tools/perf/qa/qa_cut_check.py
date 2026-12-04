"""Would the render's QA have failed these takes? Whisper large-v3-turbo on the CPU (int8), then folivox.qa.score at
each level against the fragment's text, as pipeline._best_take scores a take.

Usage (in the perf sandbox, off the card): slots.sh -n 4 -- docker exec perf-sandbox /opt/folivox/bin/python \
    /perf/qa/qa_cut_check.py /sb/results/q8-codec-l36/wav j486 j586   (q8: the takes cut at the 1,024-frame budget)
"""
import glob
import json
import sys
import wave
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from folivox.pipeline import QA_LEVELS
from folivox.qa import score, threshold_for

data = json.loads((Path(__file__).parent / "aesop_fragments.json").read_text(encoding="utf-8"))
texts = {f["id"]: f["text"] for f in data["fragments"] + data.get("joined", [])}
m = WhisperModel(glob.glob("/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/"
                           "snapshots/*")[0], device="cpu", compute_type="int8", cpu_threads=4)
folder = Path(sys.argv[1])
for fid in sys.argv[2:]:
    p = folder / f"{fid}.wav"
    with wave.open(str(p)) as w:
        sr, n = w.getframerate(), w.getnframes()
        audio = np.frombuffer(w.readframes(n), "<i2").astype(np.float32) / 32768
    segs, _ = m.transcribe(audio if sr == 16000 else p.as_posix(), language="en", temperature=0.0)
    hyp = " ".join(s.text.strip() for s in segs)
    row = {"id": fid, "frames": n / 2048 if sr == 44100 else None, "seconds": round(n / sr, 3), "hyp_end": hyp[-90:]}
    for level, base in QA_LEVELS.items():
        sc, lim = score(texts[fid], hyp, n / sr, "en", level), threshold_for(texts[fid], base, "en")
        row[level] = f"{sc:.3f} vs {lim:.3f} {'pass' if sc <= lim else 'FAIL'}"
    print(json.dumps(row))
