#!/usr/bin/env python3
"""Wave-3 audio checks. Run with: uv run --no-project --with faster-whisper --with soundfile --with numpy --with scipy python qa.py ...

  qa.py compare A.wav B.wav        cosine, max abs difference, RMS difference, SNR (dB) and length of two WAVs
  qa.py asr REF.txt A.wav [B.wav..] Whisper large-v3-turbo (faster-whisper, CPU int8) transcript and WER against REF.txt
"""
import json, re, sys
import numpy as np
import soundfile as sf


def load(path):
    x, sr = sf.read(path, dtype="float64", always_2d=True)
    return x.mean(axis=1), sr


def compare(a, b):
    x, sa = load(a); y, sb = load(b)
    n = min(len(x), len(y))
    d = x[:n] - y[:n]
    cos = float(np.dot(x[:n], y[:n]) / np.sqrt(np.dot(x[:n], x[:n]) * np.dot(y[:n], y[:n])))
    err = float(np.dot(d, d))
    return {"a": a, "b": b, "samples_a": len(x), "samples_b": len(y), "sample_rate": [sa, sb], "cosine": cos,
            "max_abs_diff": float(np.abs(d).max()), "rms_diff": float(np.sqrt(err / n)),
            "snr_db": 999.0 if err == 0 else float(10 * np.log10(np.dot(x[:n], x[:n]) / err)),
            "identical": len(x) == len(y) and err == 0}


def words(t):
    t = t.lower().replace("\u2014", " ").replace("-", " ")
    return re.sub(r"[^a-z0-9' ]+", " ", t).split()


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / max(1, len(r))


def asr(ref_path, wavs):
    from faster_whisper import WhisperModel
    ref = open(ref_path).read()
    import os
    model = WhisperModel(os.environ.get("WC_WHISPER", "large-v3-turbo"), device="cpu", compute_type="int8", cpu_threads=4)
    out = []
    for w in wavs:
        x, sr = load(w)
        from scipy.signal import resample_poly
        from math import gcd
        g = gcd(16000, sr)
        audio = resample_poly(x, 16000 // g, sr // g).astype(np.float32)  # faster-whisper takes 16 kHz mono
        segs, _ = model.transcribe(audio, language="en", beam_size=5, temperature=0.0, condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segs)
        out.append({"wav": w, "wer": round(wer(ref, text), 4), "text": text})
    return out


if __name__ == "__main__":
    if sys.argv[1] == "compare":
        print(json.dumps(compare(sys.argv[2], sys.argv[3])))
    else:
        print(json.dumps(asr(sys.argv[2], sys.argv[3:]), indent=1))
