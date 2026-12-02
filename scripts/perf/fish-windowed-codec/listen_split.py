"""Split main's and the bucketed branch's three-take S2 WAVs into takes, measure pauses and transcribe each take.

listen_split.py OUT_DIR NAME=WAV:LOG ...  (env WC_WHISPER: the faster-whisper model path)
Writes <take>-<name>.wav (PCM 16-bit) and listen.json to OUT_DIR. Never plays audio.
"""
import json, os, re, sys
import numpy as np, soundfile as sf
from math import gcd
from scipy.signal import resample_poly

HOP = 2048          # samples per Fish codec frame at 44.1 kHz
WIN = 0.010         # 10 ms analysis windows
SILENCE_DB = -40.0  # window RMS below this (dBFS) is silence
MIN_PAUSE = 0.200   # a pause is silence longer than 200 ms

def pauses(x, sr):
    n = int(sr * WIN); m = len(x) // n
    rms = np.sqrt(np.mean(x[: m * n].reshape(m, n) ** 2, axis=1) + 1e-12)
    silent = 20 * np.log10(rms) < SILENCE_DB
    runs, start = [], None
    for i, s in enumerate(list(silent) + [False]):
        if s and start is None: start = i
        if not s and start is not None:
            if (i - start) * WIN >= MIN_PAUSE: runs.append(((start * WIN), (i - start) * WIN))
            start = None
    return runs

def main():
    out = sys.argv[1]; os.makedirs(out, exist_ok=True)
    from faster_whisper import WhisperModel
    model = WhisperModel(os.environ["WC_WHISPER"], device="cpu", compute_type="int8", cpu_threads=4)
    res = {}
    for spec in sys.argv[2:]:
        name, rest = spec.split("=", 1); wav, log = rest.split(":", 1)
        x, sr = sf.read(wav, dtype="float32")
        frames = [int(v) for v in re.findall(r"fish_audio\.generated\.frames (\d+)", open(log).read())]
        assert sum(frames) * HOP == len(x), (name, sum(frames) * HOP, len(x))
        pos = 0; takes = []
        for i, f in enumerate(frames, 1):
            seg = x[pos: pos + f * HOP]; pos += f * HOP
            sf.write(os.path.join(out, f"{i}-{name}.wav"), seg, sr, subtype="PCM_16")
            p = pauses(seg, sr)
            g = gcd(16000, sr)
            audio = resample_poly(seg, 16000 // g, sr // g).astype(np.float32)
            segs, _ = model.transcribe(audio, language="en", beam_size=5, temperature=0.0, condition_on_previous_text=False)
            text = " ".join(s.text.strip() for s in segs)
            dur = len(seg) / sr; pause_total = sum(d for _, d in p)
            words = len(text.split())
            takes.append(dict(take=i, frames=f, duration_s=round(dur, 2), pauses=len(p), pause_total_s=round(pause_total, 2),
                              speech_s=round(dur - pause_total, 2), words=words,
                              words_per_min_speech=round(words / ((dur - pause_total) / 60), 1),
                              pause_list=[(round(a, 2), round(d, 2)) for a, d in p], text=text))
        res[name] = takes
    json.dump(res, open(os.path.join(out, "listen.json"), "w"), indent=1)

if __name__ == "__main__":
    main()
