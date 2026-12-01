"""Calibrate the reference clip check's edges (folivox.voices.quality, folivox.voices.likeness), 2026-12-01.

Only the bundled catalog voices (public-domain LibriVox readers) and degraded copies of them are measured, never a
reader's voice; likeness test lines are the public-domain sentences of likeness_texts.json. Runs inside the
clip-quality sandbox (homelab/folivox:fork, this branch at /w, narrate-data read-only at /data, a writable dir at /sb,
no network); every GPU step under both GPU locks, in turns under 10 minutes (--budget), resumable:

    python /w/scripts/perf/voices/clip_quality_calibrate.py make --out /sb/cal                 # CPU: copies and manifest
    python /w/scripts/perf/voices/clip_quality_calibrate.py sound --out /sb/cal                # CPU: the sound measures alone
    python /w/scripts/perf/voices/clip_quality_calibrate.py hear --out /sb/cal --budget 480    # GPU Whisper (or --device cpu)
    python /w/scripts/perf/voices/clip_quality_calibrate.py likeness --out /sb/cal --budget 480  # GPU: CosyVoice 3 lines
    python /w/scripts/perf/voices/clip_quality_calibrate.py report --out /sb/cal               # CPU: distributions, edges
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np
import soundfile as sf

SERVER = "/data/share/folivox/native/bin/v0.9.4-ubuntu-x64-cuda12.8/audiocpp_server"
MODEL = "/data/share/folivox/native/models/CosyVoice3-GGUF/cosyvoice3-q8_0.gguf"
SEED = 1234
NOISE = (20, 10, 5)  # dB SNR
REVERB = (0.3, 0.6, 1.0)  # T60 seconds
CLIP = (4.0, 8.0)  # gain
LIKENESS_VARIANTS = ("clean", "noise10", "reverb0.6", "clip8")  # clips the test lines are made with


def catalog() -> list:
    from folivox import voices

    return voices.bundled()


def swapped(transcript: str, lang: str, others: list[str]) -> str:
    """The transcript with its longest word (CJK: two characters) replaced by another reader's longest word: a typed
    word that was not said."""
    if lang in ("zh", "ja", "ko"):
        src = next((o for o in others if len(o) > 6), "天地")
        mid = len(transcript) // 2
        return transcript[:mid] + src[2:4] + transcript[mid + 2:]
    words = transcript.split()
    i = max(range(len(words)), key=lambda k: len(words[k].strip(".,;:!?»«\"'")))
    pool = [w.strip(".,;:!?»«\"'") for o in others for w in o.split()]
    new = max((w for w in pool if w.lower() != words[i].strip(".,;:!?»«\"'").lower()), key=len, default="table")
    words[i] = new + words[i][len(words[i].rstrip(".,;:!?»«\"'")):]
    return " ".join(words)


def make(out: Path) -> None:
    from folivox.voices.degrade import add_noise, add_reverb, clip

    items = []
    voices = catalog()
    for v in voices:
        x, sr = sf.read(str(v.path), dtype="float32", always_2d=True)
        x = x.mean(axis=1)
        variants = {"clean": x, **{f"noise{d}": add_noise(x, sr, d) for d in NOISE},
                    **{f"reverb{t}": add_reverb(x, sr, t) for t in REVERB},
                    **{f"clip{int(g)}": clip(x, g) for g in CLIP}}
        for name, audio in variants.items():
            path = out / "clips" / f"{v.id}--{name}.flac"
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                sf.write(str(path), audio, sr, subtype="PCM_16")
            items.append({"id": f"{v.id}--{name}", "voice": v.id, "lang": v.lang, "variant": name,
                          "wav": str(path.relative_to(out)), "transcript": v.transcript})
        others = [o.transcript for o in voices if o.lang == v.lang and o.id != v.id]
        items.append({"id": f"{v.id}--wrongword", "voice": v.id, "lang": v.lang, "variant": "wrongword",
                      "wav": f"clips/{v.id}--clean.flac", "transcript": swapped(v.transcript, v.lang, others)})
    (out / "manifest.json").write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"items": len(items), "voices": len(voices)}))


def _load(out: Path, name: str) -> dict:
    p = out / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save(out: Path, name: str, data: dict) -> None:
    part = out / (name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(out / name)


def hear(out: Path, budget: float, device: str = "cuda") -> None:
    from folivox.qa.asr import FasterWhisper
    from folivox.voices.heard import compare
    from folivox.voices.quality import measure

    items = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["items"]
    done = _load(out, "heard.json")
    asr: dict[str, object] = {}
    began = time.time()
    heard_of: dict[str, str] = {k: v["heard"] for k, v in done.items()}
    for it in sorted(items, key=lambda i: (i["lang"], i["id"])):
        if it["id"] in done:
            continue
        if budget and time.time() - began > budget:
            print(json.dumps({"stopped": "budget", "left": len([i for i in items if i["id"] not in done])}))
            break
        x, sr = sf.read(str(out / it["wav"]), dtype="float32")
        audio_key = it["wav"]
        if audio_key not in heard_of:
            if it["lang"] not in asr:
                asr[it["lang"]] = FasterWhisper(it["lang"], device=device)
            heard_of[audio_key] = asr[it["lang"]].transcribe(x, sr)
        h = compare(it["transcript"], heard_of[audio_key], it["lang"])
        done[it["id"]] = {"heard": heard_of[audio_key], "transcript": h.to_json(), "sound": measure(x, sr).to_json()}
        _save(out, "heard.json", done)
    print(json.dumps({"heard": len(done), "s": round(time.time() - began, 1)}))


def sound(out: Path) -> None:
    """The sound measures alone (CPU, no model): every clip of the manifest."""
    from folivox.voices.quality import measure

    items = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["items"]
    done = {}
    for it in items:
        if it["variant"] == "wrongword":
            continue
        x, sr = sf.read(str(out / it["wav"]), dtype="float32")
        done[it["id"]] = measure(x, sr).to_json()
    _save(out, "sound.json", done)
    print(json.dumps({"measured": len(done)}))


def likeness(out: Path, budget: float) -> None:
    os.environ.setdefault("FOLIVOX_NATIVE_DIR", str(out / "native"))
    from folivox.tts import native
    from folivox.voices.likeness import default_embedder, texts

    items = [i for i in json.loads((out / "manifest.json").read_text(encoding="utf-8"))["items"]
             if i["variant"] in LIKENESS_VARIANTS]
    done = _load(out, "renders.json")
    todo = [i for i in items if i["id"] not in done]
    if not todo:
        print(json.dumps({"renders": len(done)}))
        return
    spec = native.Spec(Path(SERVER), Path(MODEL), "cuda", "F16", native.env_threads(), family="cosyvoice3")
    srv = native.Server(spec)
    began = time.time()
    srv.start()
    print(json.dumps({"loaded_s": round(time.time() - began, 1)}), flush=True)
    emb = default_embedder()
    try:
        for it in todo:
            if budget and time.time() - began > budget:
                print(json.dumps({"stopped": "budget", "left": len([i for i in items if i["id"] not in done])}))
                break
            ref = out / "native" / "refs" / f"{it['id']}.wav"
            ref.parent.mkdir(parents=True, exist_ok=True)
            if not ref.exists():
                x, sr = sf.read(str(out / it["wav"]), dtype="float32")
                from folivox.qa.asr import _resample

                sf.write(str(ref), _resample(x, sr, 24000), 24000, subtype="PCM_16")
            names = []
            for k, line in enumerate(texts(it["lang"])[:2]):
                t0 = time.time()
                audio, sr = native.speech_request(srv.port, "cosyvoice3", line, ref, it["transcript"], SEED, 0)
                path = out / "renders" / f"{it['id']}--{k}.flac"
                path.parent.mkdir(parents=True, exist_ok=True)
                sf.write(str(path), audio, sr, subtype="PCM_16")
                names.append(str(path.relative_to(out)))
                print(json.dumps({"id": it["id"], "k": k, "s": round(time.time() - t0, 2)}), flush=True)
            done[it["id"]] = {"renders": names}
            _save(out, "renders.json", done)
    finally:
        srv.stop()
    if emb is None:
        print(json.dumps({"warning": "no campplus.onnx: embeddings left for the report step"}))


def report(out: Path) -> None:
    from folivox.voices.likeness import cosine, default_embedder

    items = {i["id"]: i for i in json.loads((out / "manifest.json").read_text(encoding="utf-8"))["items"]}
    heard = _load(out, "heard.json")
    sounds = _load(out, "sound.json")
    renders = _load(out, "renders.json")
    res: dict = {"sound": {}, "transcript": {}, "likeness": {}}
    metrics = ("snr_db", "clipped", "c50_db", "level_spread_db", "lead_s", "trail_s")
    by_variant: dict[str, dict[str, list]] = {}
    lights: dict[str, dict[str, int]] = {}
    for iid, s in (sounds or {k: h["sound"] for k, h in heard.items()}).items():
        var = items[iid]["variant"]
        for m in metrics:
            v = s.get(m)
            if v is not None:
                by_variant.setdefault(var, {}).setdefault(m, []).append(v)
    for iid, h in heard.items():
        var = items[iid]["variant"]
        lights.setdefault(var, {}).setdefault(h["transcript"]["light"], 0)
        lights[var][h["transcript"]["light"]] += 1
    pct = (5, 25, 50, 75, 95)
    res["sound"] = {var: {m: [round(float(np.percentile(vals, p)), 4) for p in pct] for m, vals in ms.items()}
                    for var, ms in sorted(by_variant.items())}
    res["transcript"] = lights
    emb = default_embedder()
    if emb is not None and renders:
        cache: dict[str, np.ndarray] = {}

        def e(rel: str) -> np.ndarray:
            if rel not in cache:
                x, sr = sf.read(str(out / rel), dtype="float32", always_2d=True)
                cache[rel] = emb.embed(x.mean(axis=1), sr)
            return cache[rel]

        own: dict[str, list] = {}
        impostor: list[float] = []
        clean_wav = {it["voice"]: it["wav"] for it in items.values() if it["variant"] == "clean"}
        lang_of = {it["voice"]: it["lang"] for it in items.values()}
        for iid, r in renders.items():
            it = items[iid]
            vecs = [e(p) for p in r["renders"]]
            own.setdefault(it["variant"], []).append(float(np.mean([cosine(v, e(it["wav"])) for v in vecs])))
            if it["variant"] == "clean":  # a render against other readers of its language: who it is not
                for other, wav in clean_wav.items():
                    if other != it["voice"] and lang_of[other] == it["lang"]:
                        impostor.append(float(np.mean([cosine(v, e(wav)) for v in vecs])))
        res["likeness"] = {"to_clip": {k: [round(float(np.percentile(v, p)), 4) for p in pct] for k, v in own.items()},
                           "impostor": [round(float(np.percentile(impostor, p)), 4) for p in pct] if impostor else [],
                           "n": {k: len(v) for k, v in own.items()}}
    _save(out, "report.json", res)
    print(json.dumps(res, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=("make", "sound", "hear", "likeness", "report"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--budget", type=float, default=0.0, help="start nothing new after this many seconds")
    ap.add_argument("--device", default="cuda", help="hear: cuda (under the GPU locks) or cpu")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    steps = {"make": lambda: make(out), "sound": lambda: sound(out), "hear": lambda: hear(out, a.budget, a.device),
             "likeness": lambda: likeness(out, a.budget), "report": lambda: report(out)}
    steps[a.step]()


if __name__ == "__main__":
    main()
