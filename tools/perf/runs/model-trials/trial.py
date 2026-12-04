"""Model trials 2026-12-02, in audio.cpp: render the shared Holmes fragments with one model and one voice through
the studio's audiocpp_server, check every take with Folivox's QA as a render does, and record speed and memory.

Runs in a fresh model-trials container per turn (homelab/folivox:fork, /opt/folivox/bin/python; turn.sh), with xall's
Folivox on PYTHONPATH (/xall/src), the trial weights at /mt, copies of the studio's engine weights at /mw (never the
studio's data volume), the inputs at /inputs and the run folder at /out:

    python /trials/trial.py --model zonos3 --voice en-peter-yearsley --start 0 --end 20 --speed 3 --out /out/zonos3/en-peter-yearsley

One call is one GPU turn: Whisper large-v3-turbo (int8_float16, as the studio) loads first, then the server (cold load
timed), one warm-up request (the speed passage), --speed timed repeats of the speed passage, then fragments
[start, end) in order, each checked by Whisper right after it is made. A turn stops between requests once --budget
seconds of requests have passed; the fragments done are kept (rows.jsonl is appended per fragment, so the next turn
continues with --start at the first missing fragment). Never a timeout or a kill mid-request.

Memory: NVML device memory read in-process (never nvidia-smi): once at the start, once a second during the turn
for the peak, and once at the end, with phase marks (whisper, server load, requests).
"""
from __future__ import annotations

import argparse
import ctypes
import difflib
import glob
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

# Paths: am5 mounts the trial weights at /mt and copies of the studio's engine weights at /mw; a rented box sets
# TRIAL_MT / TRIAL_MW to where box_fetch.sh put the same files, and TRIAL_SERVER to its image's server.
MT = os.environ.get("TRIAL_MT", "/mt")
MW = os.environ.get("TRIAL_MW", "/mw")
WHISPER_GLOB = f"{MW}/whisper-large-v3-turbo"  # mobiuslabsgmbh/faster-whisper-large-v3-turbo, the studio's QA model
SERVER = Path(os.environ.get("TRIAL_SERVER", "/opt/audiocpp/bin/audiocpp_server"))  # am5: the studio's server
INPUTS = Path(os.environ.get("TRIAL_INPUTS", "/inputs"))
QA_BASE, QA_LEVEL = 0.10, "standard"  # Folivox pipeline.QA_LEVELS["standard"]

# model key -> family, weights, session options, request options, reference sample rate
MODELS = {
    "cosyvoice3": dict(family="cosyvoice3", path=f"{MW}/cosyvoice3/cosyvoice3-q8_0.gguf",
                       weight_type="f16", ref_sr=24000),  # Folivox's default: q8_0 weights, f16 weight_type
    "fish-s2": dict(family="fish_audio", ref_sr=44100,
                    path=f"{MW}/s2pro-q8/fish-audio-s2-pro-q8_0.gguf",
                    session={"fish_audio.reference_cache_slots": 8}),  # folivox.tts.fish.native_spec
    "zonos3": dict(family="zonos3", path=f"{MT}/zonos3/gguf/backbone-ptq.gguf", ref_sr=44100,
                   request={"language": "en_us", "text_chunk_size": "600"}, send_ref_text=False),
    "qwen3-1.7b": dict(family="qwen3_tts", ref_sr=24000,
                       path=f"{MT}/qwen3-1.7b/Qwen3-TTS-12Hz-1.7B-Base-GGUF/qwen3-tts-12hz-1.7b-base-q8_0_v2.gguf",
                       request={"language": "english"}),  # the card's examples set the language
    "audio8": dict(family="audio8_tts", path=f"{MT}/audio8/audio8-tts-realistic-0.6b-q8_0.gguf", ref_sr=44100,
                   request={"text_chunk_size": "600"}),
    # Fish Drama 3 (Folivox's third local engine): the catalog's drama3-native-q3 build, all on the card (no CPU experts)
    "fish-drama3": dict(family="fish_drama3", path=f"{MW}/drama3/drama-3-backbone-8bit-experts-Q3_K_S.gguf", ref_sr=44100),
    "voxcpm2": dict(family="voxcpm2", path=f"{MT}/voxcpm2/VoxCPM2-GGUF/voxcpm2-q8_0.gguf", ref_sr=44100),
    # Lure's card: always set language english ("auto uses a different prompt and hurts quality")
    "lure": dict(family="qwen3_tts", path=f"{MT}/lure", ref_sr=24000, request={"language": "english"}),
}

_NVML = None


def gpu_mib() -> int:
    global _NVML
    if _NVML is None:
        lib = ctypes.CDLL("libnvidia-ml.so.1")
        lib.nvmlInit_v2()
        h = ctypes.c_void_p()
        lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h))
        _NVML = (lib, h)
    lib, h = _NVML

    class Mem(ctypes.Structure):
        _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]
    m = Mem()
    if lib.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m)) != 0:
        raise RuntimeError("nvmlDeviceGetMemoryInfo failed")
    return int(m.used // 2**20)


class Watch:
    """NVML once a second in this process; each phase keeps its peak."""

    def __init__(self):
        self.phase, self.peaks, self._stop = "start", {}, threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                v = gpu_mib()
                self.peaks[self.phase] = max(self.peaks.get(self.phase, 0), v)
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(1.0)

    def mark(self, phase):
        self.phase = phase
        try:
            v = gpu_mib()
            self.peaks[phase] = max(self.peaks.get(phase, 0), v)
        except Exception:  # noqa: BLE001
            pass

    def stop(self):
        self._stop.set()
        self._t.join(3)


def voices_dir() -> Path:
    import folivox.voices
    return Path(folivox.voices.__file__).parent  # Folivox's bundled public-domain LibriVox voices


def ref_wav(voice: str, sr: int, out: Path) -> Path:
    dst = out / "refs" / f"{voice}-{sr}.wav"
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voices_dir() / f"{voice}.flac"), "-ac", "1",
                        "-ar", str(sr), "-c:a", "pcm_s16le", str(dst)], check=True)
    return dst


def request(port, m, text, ref, ref_text, seed):
    import urllib.error
    import urllib.request

    from folivox.tts import native

    fam = m["family"]
    if fam in ("cosyvoice3", "fish_audio", "fish_drama3"):  # exactly the studio's body
        return native.speech_request(port, fam, text, ref, ref_text, seed, 0)
    body = {"model": fam, "input": text, "voice_ref": str(ref), "seed": int(seed), "response_format": "wav"}
    if m.get("send_ref_text", True):
        body["reference_text"] = ref_text
    if m.get("request"):
        body["options"] = dict(m["request"])
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/audio/speech",
                                 json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=None) as r:  # noqa: S310 (loopback)
            data = r.read()
    except urllib.error.HTTPError as e:
        raise native.Refused(e.code, e.read()[:400].decode("utf-8", "replace")) from None
    return native.decode_wav(data)


class LogTail:
    """New server log lines since the last call that warn about a cut or a budget."""

    KEY = re.compile(r"budget|incomplete|max_tokens|truncat|retry|bad ?case|warn", re.I)

    def __init__(self, path: Path):
        self.path, self.pos = path, path.stat().st_size if path.exists() else 0

    def read(self) -> list[str]:
        if not self.path.exists():
            return []
        with self.path.open("rb") as f:
            f.seek(self.pos)
            data = f.read()
            self.pos = f.tell()
        return [ln.strip()[:240] for ln in data.decode("utf-8", "replace").splitlines()
                if self.KEY.search(ln) and "[TIMING" not in ln][:12]


def word_level(src: str, hyp: str) -> dict:
    """WER on Folivox's canonical forms, and the words lost or added at the start and end of the fragment."""
    from folivox.qa import canonical, levenshtein

    r, h = canonical(src, "en").split(), canonical(hyp, "en").split()
    # word-level Levenshtein: map words to code points
    vocab = {w: chr(0x4E00 + i) for i, w in enumerate(dict.fromkeys(r + h))}
    wer = levenshtein("".join(vocab[w] for w in r), "".join(vocab[w] for w in h)) / max(1, len(r))
    sm = difflib.SequenceMatcher(None, r, h, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size]
    if not blocks:
        return {"wer": round(wer, 4), "ref_words": len(r), "hyp_words": len(h), "lost_start": len(r),
                "lost_end": 0, "added_start": len(h), "added_end": 0, "lost_end_words": r[-5:], "added_end_words": []}
    first, last = blocks[0], blocks[-1]
    return {"wer": round(wer, 4), "ref_words": len(r), "hyp_words": len(h),
            "lost_start": first.a, "added_start": first.b,
            "lost_end": len(r) - (last.a + last.size), "added_end": len(h) - (last.b + last.size),
            "lost_end_words": r[last.a + last.size:][:8], "added_end_words": h[last.b + last.size:][:8]}


def repeats(src: str, hyp: str) -> list[str]:
    """Word trigrams heard more often than the text has them: a repeat or a loop."""
    from collections import Counter

    from folivox.qa import canonical

    def grams(ws):
        return Counter(tuple(ws[i:i + 3]) for i in range(len(ws) - 2))
    r, h = grams(canonical(src, "en").split()), grams(canonical(hyp, "en").split())
    return [" ".join(g) for g, n in h.items() if n > r.get(g, 0) and n >= 2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=sorted(MODELS))
    ap.add_argument("--voice", required=True)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=10**6)
    ap.add_argument("--speed", type=int, default=0, help="timed warm repeats of the speed passage")
    ap.add_argument("--budget", type=float, default=420.0, help="seconds of requests after which the turn ends")
    ap.add_argument("--threads", type=int, default=12)  # the studio's FOLIVOX_NATIVE_THREADS
    ap.add_argument("--out", required=True)
    ap.add_argument("--retakes", type=int, default=0,
                    help="takes after a failed first take, each with the next seed (+7919, as pipeline._seed), until one passes")
    ap.add_argument("--only", default="", help="comma-separated fragment ids to run (others in range are skipped)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ["FOLIVOX_NATIVE_DIR"] = str(out / "native")
    from folivox.audio import postprocess
    from folivox.qa import cer, score, strip_hallucinations, threshold_for
    from folivox.qa.asr import ASR, FasterWhisper
    from folivox.tts import native, native_setup

    m = MODELS[a.model]
    cat = {v["id"]: v for v in json.loads((voices_dir() / "catalog.json").read_text(encoding="utf-8"))}
    voice = cat[a.voice]
    ref = ref_wav(a.voice, m["ref_sr"], out)
    data = json.loads((INPUTS / "fragments.json").read_text(encoding="utf-8"))
    frags = [f for f in data["fragments"] if a.start <= f["index"] < a.end]
    if a.only:
        keep = set(a.only.split(","))
        frags = [f for f in frags if f["id"] in keep]
    speed = data["speed"]
    turn = {"model": a.model, "voice": a.voice, "start": a.start, "end": a.end, "started": time.strftime("%FT%TZ", time.gmtime()),
            "server": str(SERVER), "server_version": native_setup.version_text(SERVER).strip().splitlines()[:2],
            "weights": m["path"], "threads": a.threads, "gpu_start_mib": gpu_mib()}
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

    opts = dict(m.get("session", {}))
    wt = native.WEIGHT_TYPES[m["weight_type"]] if m.get("weight_type") else "native"
    spec = native.Spec(SERVER, Path(m["path"]), "cuda", wt, a.threads, family=m["family"],
                       options=tuple(sorted(opts.items())))
    srv = native.Server(spec)
    turn["session_options"] = srv.session_options()
    watch.mark("server_load")
    t0 = time.time()
    srv.start()
    turn["load_s"] = round(time.time() - t0, 2)
    turn["gpu_after_load_mib"] = gpu_mib()
    log = LogTail(native_setup.log_file())
    rows_path = out / "rows.jsonl"
    done = set()
    if rows_path.exists():
        done = {json.loads(ln)["id"] for ln in rows_path.read_text(encoding="utf-8").splitlines() if ln.strip()}
    try:
        watch.mark("warmup")
        t0 = time.time()
        audio, sr = request(srv.port, m, speed["text"], ref, voice["transcript"], 1)
        turn["warmup_s"] = round(time.time() - t0, 2)
        turn["warmup_audio_s"] = round(len(audio) / sr, 2)
        log.read()
        watch.mark("speed")
        sp = []
        for i in range(a.speed):
            t0 = time.time()
            audio, sr = request(srv.port, m, speed["text"], ref, voice["transcript"], 1 + i)
            sp.append({"wall_s": round(time.time() - t0, 3), "audio_s": round(len(audio) / sr, 3)})
            import soundfile as sf
            (out / "wav").mkdir(exist_ok=True)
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
            def take(seed):
                t0 = time.time()
                audio, sr = request(srv.port, m, f["text"], ref, voice["transcript"], seed)
                wall = time.time() - t0
                warn = log.read()
                raw_s = len(audio) / sr
                post = postprocess(audio, sr)
                dur = len(post) / sr
                t1 = time.time()
                hyp, words = asr.transcribe_words(post, sr) if dur > 0.05 else ("", [])
                qa_s = time.time() - t1
                sc = score(f["source"], hyp, dur, "en", QA_LEVEL)
                lim = threshold_for(f["source"], QA_BASE, "en")
                stripped = strip_hallucinations(hyp, f["source"], "en")
                row = {"id": f["id"], "index": f["index"], "chars": len(f["text"]), "seed": seed, "wall_s": round(wall, 3),
                       "audio_raw_s": round(raw_s, 3), "audio_s": round(dur, 3), "sr": sr, "qa_s": round(qa_s, 3),
                       "score": sc, "limit": lim, "pass": sc <= lim, "cer": round(cer(f["source"], stripped, "en"), 4),
                       **word_level(f["source"], stripped), "repeats": repeats(f["source"], hyp),
                       "at_fish_budget": native.at_budget(len(audio), sr) if m["family"] in ("fish_audio", "fish_drama3", "audio8_tts") else None,
                       "log_warnings": warn, "hyp": hyp,
                       "last_word_end": round(words[-1][2], 2) if words else None, "gpu_mib": gpu_mib()}
                return row, post, sr

            row, post, sr = take(1000 + f["index"])
            if a.retakes and not row["pass"]:
                keys = ("seed", "wall_s", "audio_s", "score", "limit", "pass", "wer", "cer", "lost_end", "added_end",
                        "repeats", "at_fish_budget", "hyp")
                takes = [{k: row.get(k) for k in keys}]
                for k in range(1, a.retakes + 1):
                    r2, p2, s2 = take(1000 + f["index"] + 7919 * k)
                    takes.append({kk: r2.get(kk) for kk in keys})
                    import soundfile as sf
                    (out / "wav").mkdir(exist_ok=True)
                    sf.write(str(out / "wav" / f"{f['id']}-take{k + 1}.wav"), p2, s2, subtype="PCM_16")
                    if r2["pass"]:
                        break
                row["takes"] = takes
                row["passed_on_take"] = next((i + 1 for i, x in enumerate(takes) if x["pass"]), None)
            import soundfile as sf
            (out / "wav").mkdir(exist_ok=True)
            sf.write(str(out / "wav" / f"{f['id']}.wav"), post, sr, subtype="PCM_16")
            with rows_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
            print(json.dumps({k: row[k] for k in ("id", "chars", "wall_s", "audio_s", "score", "pass", "wer",
                                                  "lost_end", "added_end")}), flush=True)
        turn["fragments_done"] = n
        turn["requests_s"] = round(time.time() - t_req, 1)
        turn["alive_after"] = srv.alive()
    finally:
        watch.mark("stopping")
        srv.stop()
        turn["gpu_after_server_stop_mib"] = gpu_mib()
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
