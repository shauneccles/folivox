"""Whisper large-v3-turbo int8 on the CPU at several thread counts, alone (2026-12-04, Drama 3 VRAM line A).

Transcribes the given WAVs (public-domain Drama 3 takes from the re-sweep) with faster-whisper on the CPU, as the
render's QA would (temperature 0, beam 1, no previous text), at each --threads value, and prints the seconds per take
and the text, so the text can be compared with the GPU's int8_float16 transcript of the same take.

Usage (in a container from the studio's image, off the GPU, weights from $BIG_SCRATCH/model-weights):
    /opt/folivox/bin/python -u /perf/audiocpp/drama3-vram/cpu_whisper_threads.py --threads 2,4,8 /sb/results/rs-pB/l31/f001.wav
"""
import argparse
import json
import time

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel

W = "/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/local"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", default="2,4,8")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("wavs", nargs="+")
    a = ap.parse_args()
    audio = {}
    for p in a.wavs:
        x, sr = sf.read(p, dtype="float32", always_2d=True)
        x = x.mean(axis=1)
        if sr != 16000:
            from scipy.signal import resample_poly
            from math import gcd
            g = gcd(sr, 16000)
            x = resample_poly(x, 16000 // g, sr // g).astype(np.float32)
        audio[p] = x
    for th in [int(t) for t in a.threads.split(",")]:
        t0 = time.time()
        m = WhisperModel(W, device=a.device, compute_type="int8" if a.device == "cpu" else "int8_float16",
                         cpu_threads=th)
        load = time.time() - t0
        for p, x in audio.items():
            t = time.time()
            segs, _ = m.transcribe(x, language="en", beam_size=1, condition_on_previous_text=False, vad_filter=False,
                                   temperature=0.0)
            text = " ".join(s.text.strip() for s in segs).strip()
            print(json.dumps({"threads": th, "device": a.device, "load_s": round(load, 2), "wav": p.split("/sb/")[-1],
                              "audio_s": round(len(x) / 16000, 2), "qa_s": round(time.time() - t, 2), "text": text}),
                  flush=True)
        del m


if __name__ == "__main__":
    main()
