"""Model trials 2026-12-02, owner-only models: the same turn as trial.py (Whisper large-v3-turbo int8_float16 resident
as in the studio, a warm-up and --speed timed repeats of the speed passage, then fragments [start, end) in order, each
post-processed and checked by Folivox's QA right after it is made), but the model runs in its own container, reached
over HTTP: Tontaube's own server (POST /predict) or raon_server.py (POST /synth). The row fields, QA, WER and memory
reads are trial.py's own functions, so the numbers compare with the in-audio.cpp trials and the baselines.

Runs inside the model-trials-b sandbox (homelab/folivox:fork, xall's Folivox at /xall/src, inputs at /inputs):

    python /trials/trial_owner.py --model tontaube --url http://trial-backend-b:8080 --voice en-peter-yearsley \
        --start 0 --end 40 --speed 3 --load-s 61.2 --out /out/tontaube/en-peter-yearsley

--load-s is the backend's cold load (container start to ready), timed by turn_owner.sh. GPU memory is the device
total read through NVML (Whisper, the backend and anything else on the card), as trial.py reads it.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trial import QA_BASE, QA_LEVEL, Watch, gpu_mib, repeats, voices_dir, word_level  # noqa: E402

VOICES = voices_dir()  # Folivox's bundled public-domain LibriVox voices

TONTAUBE = {"language": "english", "tag": "audiobook", "format": "wav"}  # the card's audiobook style; else defaults


def post(url: str, body: dict) -> tuple[bytes, dict]:
    req = urllib.request.Request(url, json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=None) as r:  # noqa: S310 (the backend on the trial network)
        return r.read(), dict(r.headers)


def synth(a, text: str, ref_b64: str, ref_text: str, seed: int):
    """(audio float32 mono, sample rate, engine info) for one request."""
    import soundfile as sf

    if a.model == "tontaube":
        data, _ = post(f"{a.url}/predict", {**TONTAUBE, "text": text, "voice_audio_b64": ref_b64, "seed": seed})
        js = json.loads(data)
        wav = base64.b64decode(js.pop("audio_b64"))
        info = {k: v for k, v in js.items() if k not in ("codebook_tokens",) and len(json.dumps(v)) < 2000}
    else:
        wav, hdr = post(f"{a.url}/synth", {"text": text, "ref_b64": ref_b64, "ref_ext": "flac", "ref_text": ref_text,
                                           "seed": seed})
        info = {"synth_s": float(hdr.get("X-Synth-Seconds", "nan")), "torch_peak_mib": int(hdr.get("X-Torch-Peak-MiB", -1))}
    audio, sr = sf.read(io.BytesIO(wav), dtype="float32", always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return audio, sr, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=["tontaube", "raon"])
    ap.add_argument("--url", required=True)
    ap.add_argument("--voice", required=True)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=10**6)
    ap.add_argument("--speed", type=int, default=0)
    ap.add_argument("--budget", type=float, default=360.0)
    ap.add_argument("--load-s", type=float, default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    (out / "wav").mkdir(parents=True, exist_ok=True)
    import glob

    import soundfile as sf

    from folivox.audio import postprocess
    from folivox.qa import cer, score, strip_hallucinations, threshold_for
    from folivox.qa.asr import ASR, FasterWhisper
    WHISPER_GLOB = "/mw/whisper-large-v3-turbo"  # a copy of the studio's model, outside narrate-data

    cat = {v["id"]: v for v in json.loads((VOICES / "catalog.json").read_text(encoding="utf-8"))}
    voice = cat[a.voice]
    ref_b64 = base64.b64encode((VOICES / f"{a.voice}.flac").read_bytes()).decode()
    data = json.loads(Path("/inputs/fragments.json").read_text(encoding="utf-8"))
    frags = [f for f in data["fragments"] if a.start <= f["index"] < a.end]
    speed = data["speed"]
    with urllib.request.urlopen(f"{a.url}/readyz") as r:  # noqa: S310
        ready = r.read().decode("utf-8", "replace")[:1500]
    turn = {"model": a.model, "voice": a.voice, "start": a.start, "end": a.end,
            "started": time.strftime("%FT%TZ", time.gmtime()), "backend": a.url, "backend_ready": ready,
            "load_s": a.load_s, "gpu_start_mib": gpu_mib()}
    watch = Watch()
    watch.mark("whisper_load")
    t0 = time.time()
    from faster_whisper import WhisperModel
    import torch  # noqa: F401  (the pip CUDA libraries, as a render loads them before Whisper)
    asr = FasterWhisper.__new__(FasterWhisper)
    ASR.__init__(asr, "en")
    asr.compute_type, asr.device, asr.model = "int8_float16", "cuda", sorted(glob.glob(WHISPER_GLOB))[-1]
    asr._fw = WhisperModel(asr.model, device="cuda", compute_type="int8_float16")
    turn["whisper_load_s"] = round(time.time() - t0, 2)
    turn["gpu_after_whisper_mib"] = gpu_mib()
    rows_path = out / "rows.jsonl"
    done = set()
    if rows_path.exists():
        done = {json.loads(ln)["id"] for ln in rows_path.read_text(encoding="utf-8").splitlines() if ln.strip()}
    try:
        watch.mark("warmup")
        t0 = time.time()
        audio, sr, _ = synth(a, speed["text"], ref_b64, voice["transcript"], 1)
        turn["warmup_s"] = round(time.time() - t0, 2)
        turn["warmup_audio_s"] = round(len(audio) / sr, 2)
        watch.mark("speed")
        sp = []
        for i in range(a.speed):
            t0 = time.time()
            audio, sr, info = synth(a, speed["text"], ref_b64, voice["transcript"], 1 + i)
            sp.append({"wall_s": round(time.time() - t0, 3), "audio_s": round(len(audio) / sr, 3), "info": info})
            sf.write(str(out / "wav" / f"speed-{i}.wav"), audio, sr, subtype="PCM_16")
        turn["speed_runs"] = sp
        watch.mark("requests")
        t_req = time.time()
        n = 0
        for f in frags:
            if f["id"] in done:
                continue
            if time.time() - t_req > a.budget:
                turn["stopped_at"] = f["index"]
                break
            t0 = time.time()
            audio, sr, info = synth(a, f["text"], ref_b64, voice["transcript"], 1000 + f["index"])
            wall = time.time() - t0
            raw_s = len(audio) / sr
            post_ = postprocess(audio, sr)
            dur = len(post_) / sr
            t1 = time.time()
            hyp, words = asr.transcribe_words(post_, sr) if dur > 0.05 else ("", [])
            qa_s = time.time() - t1
            sc = score(f["source"], hyp, dur, "en", QA_LEVEL)
            lim = threshold_for(f["source"], QA_BASE, "en")
            stripped = strip_hallucinations(hyp, f["source"], "en")
            row = {"id": f["id"], "index": f["index"], "chars": len(f["text"]), "wall_s": round(wall, 3),
                   "audio_raw_s": round(raw_s, 3), "audio_s": round(dur, 3), "sr": sr, "qa_s": round(qa_s, 3),
                   "score": sc, "limit": lim, "pass": sc <= lim, "cer": round(cer(f["source"], stripped, "en"), 4),
                   **word_level(f["source"], stripped), "repeats": repeats(f["source"], hyp),
                   "at_fish_budget": None, "engine_info": info, "hyp": hyp,
                   "last_word_end": round(words[-1][2], 2) if words else None, "gpu_mib": gpu_mib()}
            sf.write(str(out / "wav" / f"{f['id']}.wav"), post_, sr, subtype="PCM_16")
            with rows_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
            print(json.dumps({k: row[k] for k in ("id", "chars", "wall_s", "audio_s", "score", "pass", "wer",
                                                  "lost_end", "added_end")}), flush=True)
        turn["fragments_done"] = n
        turn["requests_s"] = round(time.time() - t_req, 1)
    finally:
        watch.mark("stopping")
        asr.close()
        time.sleep(1.0)
        turn["gpu_end_mib"] = gpu_mib()
        watch.stop()
        turn["gpu_peaks_mib"] = watch.peaks
        turn["ended"] = time.strftime("%FT%TZ", time.gmtime())
        with (out / "turns.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(turn, ensure_ascii=False) + "\n")
        print("TURN " + json.dumps({k: turn.get(k) for k in ("model", "voice", "load_s", "warmup_s", "fragments_done",
                                                           "stopped_at", "gpu_start_mib", "gpu_peaks_mib", "gpu_end_mib")}),
              flush=True)


if __name__ == "__main__":
    main()
