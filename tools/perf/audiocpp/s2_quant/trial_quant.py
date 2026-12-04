"""Fish S2 slow AR at Q6_K and Q4_K (combined plan item 13): the model-trials harness with two more models.

    python trial_quant.py --model fish-s2-q4k --voice en-peter-yearsley --start 0 --end 24 \
        --out /out/fish-s2-q4k/en-peter-yearsley

Registers fish-s2-q6k and fish-s2-q4k beside the harness's fish-s2 (q8_0): the same family, session options and
request body, only the weights differ. QUANT_DIR (default /mq) holds the files made by quantize.sh; Q8_PATH overrides
the q8_0 path (default the harness's /mw/s2pro-q8/...). Everything else is trial.py: same server, Whisper QA, rows and
turns files. The harness directory (default /trials) is on sys.path.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.environ.get("TRIALS_DIR", "/trials"))
import trial  # noqa: E402

QUANT_DIR = os.environ.get("QUANT_DIR", "/mq")
base = trial.MODELS["fish-s2"]
if os.environ.get("Q8_PATH"):
    base["path"] = os.environ["Q8_PATH"]
for key, name in (("fish-s2-q6k", "q6_k"), ("fish-s2-q4k", "q4_k")):
    trial.MODELS[key] = dict(base, path=f"{QUANT_DIR}/fish-audio-s2-pro-{name}.gguf")

if __name__ == "__main__":
    trial.main()
