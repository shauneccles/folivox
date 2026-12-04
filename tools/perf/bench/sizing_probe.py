"""Drama 3's CPU-expert layer count with the QA's Whisper loaded first, as a render does (pipeline: the recogniser
loads before the engine): free card memory, what asr.card_held_mib() credits back, and the count drama3_options
picks, before Whisper, after it loads, and after it has transcribed a take.

Usage (in the perf sandbox, the GPU locks held): docker exec perf-sandbox /opt/folivox/bin/python \
    /perf/bench/sizing_probe.py /sb/results/q8-d3-l31/wav/f02.wav
"""
import json
import sys
import wave
from pathlib import Path

import numpy as np
import torch  # noqa: F401 — loads the CUDA libraries faster-whisper needs (libcublas), as a render's process has them

from folivox.qa import asr
from folivox.tts import native_setup as ns

GGUF = Path("/data/share/folivox/engines/drama3-native-q3/weights/drama-3-backbone-8bit-experts-Q3_K_S.gguf")


def state(stage):
    total = ns.nvidia_memory_gb(0)
    return {"stage": stage, "free_gib": round(ns.nvidia_free_gb(0), 3), "held_mib": round(asr.card_held_mib()),
            "budget_gib": round(ns.drama3_budget_gb(total, 0), 3), "residents_gib": round(ns.drama3_residents_gb(total), 3),
            "layers": dict(ns.drama3_options(GGUF, "cuda", 0)).get("fish_drama3.cpu_expert_layers")}


rows = [state("nothing loaded")]
print(json.dumps(rows[0]), flush=True)
model = asr.FasterWhisper("en", device="cuda")
rows.append(state(f"Whisper {model.compute_type} loaded"))
print(json.dumps(rows[1]), flush=True)
with wave.open(sys.argv[1]) as w:
    sr, audio = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
model.transcribe(audio, sr)
rows.append(state("after one transcription"))
print(json.dumps(rows[2]), flush=True)
