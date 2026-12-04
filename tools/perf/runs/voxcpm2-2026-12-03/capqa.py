"""Is VoxCPM2 at a 481,280-sample encoder room worse than at audio.cpp's 240,000, or only different? CPU backend only
(no GPU: NVRM at its limit, 2026-12-04). 3 public-domain passages x 2 catalog voices at each room, one seed, then the
studio's own QA on CPU: Whisper WER against the text, and CAM++ likeness of each take to its voice's sample."""
import dataclasses, hashlib, json, re, shutil, sys, time
from pathlib import Path

import numpy as np
import soundfile as sf

from folivox import voices
from folivox.tts import native, voxcpm2, weights
from folivox.tts.voice import load_voice

OUT = Path("/out")
PASSAGES = [
    "To Sherlock Holmes she is always the woman. I have seldom heard him mention her under any other name.",
    "Alice was beginning to get very tired of sitting by her sister on the bank, and of having nothing to do.",
    "It is a truth universally acknowledged, that a single man in possession of a good fortune, must be in want of a wife.",
]
VOICES = ["en-peter-yearsley", "en-anna-simon"]
SEED = 11
real = voxcpm2.spec
takes = []
for room in (voxcpm2.DEFAULT_CAPACITY, voxcpm2.CAPACITY):
    opts = () if room == voxcpm2.DEFAULT_CAPACITY else ((voxcpm2.CAPACITY_OPTION, room),)
    voxcpm2.spec = lambda *a, **k: dataclasses.replace(real(*a, **k), options=opts)
    e = voxcpm2.VoxCPM2Engine(backend="cpu")
    for vid in VOICES:
        v = voices.find(vid)
        voice = load_voice(v.path, v.transcript)
        for i, text in enumerate(PASSAGES):
            t = time.time()
            audio, _ = e.synthesize_audio(text, voice, SEED, 1.0)
            f = OUT / f"{room}-{vid}-{i}.wav"
            sf.write(str(f), audio, e.sample_rate)
            takes.append({"room": room, "voice": vid, "i": i, "secs": round(time.time() - t, 1),
                          "audio_s": round(len(audio) / e.sample_rate, 2),
                          "sha": hashlib.sha256(audio.tobytes()).hexdigest()[:16], "file": str(f)})
            print("TAKE", json.dumps(takes[-1]), flush=True)
    e.close()
    native.shutdown_all()

# the studio's QA on CPU
from folivox.qa.asr import FasterWhisper
from folivox.voices import likeness

dst = weights.default_model_dir() / "campplus.onnx"
dst.parent.mkdir(parents=True, exist_ok=True)
if not dst.is_file():
    shutil.copy("/w/campplus.onnx", dst)
asr = FasterWhisper(language="en", device="cpu", compute_type="int8")
emb = likeness.default_embedder()
assert emb is not None, "CAM++ not available"

def words(s):
    return re.sub(r"[^a-z' ]", " ", s.lower()).split()

def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev = cur
    return d[len(h)] / max(1, len(r))

refemb = {}
for vid in VOICES:
    v = voices.find(vid)
    a, sr = sf.read(str(v.path), dtype="float32")
    refemb[vid] = emb.embed(a if a.ndim == 1 else a.mean(1), sr)
for t in takes:
    a, sr = sf.read(t["file"], dtype="float32")
    hyp = asr.transcribe(a, sr) if hasattr(asr, "transcribe") else asr(a, sr)
    hyp = hyp if isinstance(hyp, str) else getattr(hyp, "text", str(hyp))
    t["hyp"] = hyp
    t["wer"] = round(wer(PASSAGES[t["i"]], hyp), 4)
    t["likeness"] = round(likeness.cosine(emb.embed(a, sr), refemb[t["voice"]]), 4)
summary = {}
for room in (voxcpm2.DEFAULT_CAPACITY, voxcpm2.CAPACITY):
    rows = [t for t in takes if t["room"] == room]
    summary[room] = {"wer_mean": round(float(np.mean([t["wer"] for t in rows])), 4),
                     "likeness_mean": round(float(np.mean([t["likeness"] for t in rows])), 4),
                     "synth_s": round(float(np.sum([t["secs"] for t in rows])), 1)}
print("CAPQA " + json.dumps({"summary": summary, "takes": [{k: v for k, v in t.items() if k != "file"} for t in takes]}))
