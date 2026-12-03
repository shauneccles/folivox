"""Fish S2 bucketed slow-step attention (2026-12-02): reproducibility, speed and memory of audio.cpp server builds.

    python s2_bucket_check.py run --bin-root DIR --variants main,bk-main --model fish-audio-s2-pro-q8_0.gguf \
        --voice AUDIOCPP/assets/resources/b.wav --out OUT [--orders S,L,S L,S,S]
    python s2_bucket_check.py qa --out OUT [--whisper DIR]     # needs faster-whisper and folivox (Folivox's QA score)
    python s2_bucket_check.py summary OUT [OUT ...]

run: for each variant (DIR/<variant>/audiocpp_server) and each order, starts a fresh server (fish_audio, task clon,
CUDA, --log) and sends the requests in that order: S is the first sentence of the Gettysburg Address, L the whole
address (public domain), with the repository's sample voice assets/resources/b.wav and seed 7, as in
s2_order_repro.py. Each request's WAV, sha256 and wall time are kept, with the fish_audio.ar.profile lines of the
generate calls it made (Fish splits L into several), and the GPU memory in use (NVML in this process, no nvidia-smi)
before the server starts, once it is ready and after each request. A request has no timeout and is never killed; the
server gets SIGTERM once every request has returned. Results: OUT/<variant>/<order>/result.json and the WAVs.

qa: transcribes every distinct WAV under OUT once with faster-whisper large-v3-turbo (float16, the studio's QA model)
and scores it with Folivox's QA score against the text (the studio's standard level); writes OUT/qa.json.

summary: per variant, the hashes per order and position, whether S is the same on a fresh server and after L, and the
slow-step (step_graph_ms / step_runs) and fast-AR times per frame over all generate calls.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import glob
import hashlib
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

S = ("Four score and seven years ago our fathers brought forth on this continent, a new nation, conceived in Liberty, "
     "and dedicated to the proposition that all men are created equal.")
L = (S + " Now we are engaged in a great civil war, testing whether that nation, or any nation so conceived and so "
     "dedicated, can long endure. We are met on a great battle-field of that war. We have come to dedicate a portion "
     "of that field, as a final resting place for those who here gave their lives that that nation might live. It is "
     "altogether fitting and proper that we should do this. But, in a larger sense, we can not dedicate, we can not "
     "consecrate, we can not hallow this ground. The brave men, living and dead, who struggled here, have consecrated "
     "it, far above our poor power to add or detract. The world will little note, nor long remember what we say here, "
     "but it can never forget what they did here. It is for us the living, rather, to be dedicated here to the "
     "unfinished work which they who fought here have thus far so nobly advanced. It is rather for us to be here "
     "dedicated to the great task remaining before us, that from these honored dead we take increased devotion to "
     "that cause for which they gave the last full measure of devotion, that we here highly resolve that these dead "
     "shall not have died in vain, that this nation, under God, shall have a new birth of freedom, and that "
     "government of the people, by the people, for the people, shall not perish from the earth.")
TEXTS = {"S": S, "L": L}
VOICE_TEXT = ("Some call me nature. Others call me Mother Nature. I have been here for over four and a half billion "
              "years.")
PROFILE = re.compile(r"fish_audio\.ar\.profile\.(\w+) ([0-9.eE+-]+)\s*$")
WHISPER_GLOB = "/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/*"

_NVML = None


def gpu_mib() -> int | None:
    """GPU memory in use on device 0, from NVML in this process (never nvidia-smi)."""
    global _NVML
    try:
        if _NVML is None:
            lib = ctypes.CDLL("libnvidia-ml.so.1")
            lib.nvmlInit_v2()
            handle = ctypes.c_void_p()
            lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle))
            _NVML = (lib, handle)
        lib, handle = _NVML

        class Mem(ctypes.Structure):
            _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]
        mem = Mem()
        if lib.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(mem)) != 0:
            return None
        return int(mem.used // 2**20)
    except OSError:
        return None


def generate_calls(log_text: str) -> list[dict]:
    """The fish_audio.ar.profile block of each generate call, in order.

    Each block starts with graph_build_prefill_ms.
    """
    calls: list[dict] = []
    for line in log_text.splitlines():
        m = PROFILE.search(line)
        if not m:
            continue
        if m[1] == "graph_build_prefill_ms" or not calls:
            calls.append({})
        calls[-1][m[1]] = float(m[2])
    return calls


def run_order(server: Path, model: str, voice: str, order: str, out: Path, port: int, seed: int,
              gpu_read: str = "each") -> dict:
    out.mkdir(parents=True, exist_ok=True)
    cfg = {"host": "127.0.0.1", "port": port, "backend": "cuda", "lazy_load": False, "max_loaded_models": 1,
           "models": [{"id": "fish_audio", "family": "fish_audio", "path": model, "task": "clon", "mode": "offline"}]}
    (out / "server.json").write_text(json.dumps(cfg))
    log = out / "server.log"
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = ":".join(p for p in [str(server.parent), env.get("LD_LIBRARY_PATH", "")] if p)
    gpu = {"before_server": gpu_mib()} if gpu_read == "each" else {}
    t0 = time.time()
    argv = [str(server), "--config", str(out / "server.json"), "--no-ui", "--log", "--log-file", str(log)]
    proc = subprocess.Popen(argv,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(server.parent), env=env)
    rows = []
    try:
        url = f"http://127.0.0.1:{port}"
        for _ in range(900):
            try:
                urllib.request.urlopen(url + "/v1/models", timeout=2).read()
                break
            except OSError:
                if proc.poll() is not None:
                    sys.exit(f"server exited with {proc.returncode}; see {log}")
                time.sleep(1)
        if gpu_read == "each":
            gpu["ready"] = gpu_mib()
        load_s = round(time.time() - t0, 2)
        for i, name in enumerate(order.split(",")):
            body = {"model": "fish_audio", "input": TEXTS[name], "voice_ref": str(Path(voice).resolve()),
                    "reference_text": VOICE_TEXT, "seed": seed, "response_format": "wav"}
            req = urllib.request.Request(url + "/v1/audio/speech", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            t1 = time.time()
            data = urllib.request.urlopen(req, timeout=None).read()
            wall = time.time() - t1
            (out / f"{i}-{name}.wav").write_bytes(data)
            # The audio length in seconds, from the canonical 44-byte header's rate, channels and sample width.
            sr = int.from_bytes(data[24:28], "little") if len(data) > 44 else 0
            frame_bytes = int.from_bytes(data[22:24], "little") * int.from_bytes(data[34:36], "little") // 8
            audio_s = (len(data) - 44) / (frame_bytes * sr) if sr and frame_bytes else 0.0
            row = {"n": i, "text": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                   "audio_s": round(audio_s, 3), "wall_s": round(wall, 3),
                   "gpu_mib_after": gpu_mib() if gpu_read == "each" else None,
                   "log_offset": log.stat().st_size if log.exists() else 0}
            rows.append(row)
            print(json.dumps({k: row[k] for k in ("n", "text", "sha256", "bytes", "wall_s")}), flush=True)
        if gpu_read == "end":
            gpu["end"] = gpu_mib()  # one read once every request has returned: the server still holds its buffers
    finally:
        proc.send_signal(signal.SIGTERM)  # every request has returned: the server is idle
        proc.wait()
    text = log.read_text(errors="replace")
    start = 0
    for row in rows:  # the generate calls whose profile lines were logged while this request ran
        row["calls"] = generate_calls(text[start:row["log_offset"]])
        start = row["log_offset"]
    result = {"order": order, "server": str(server), "load_s": load_s, "gpu_mib": gpu, "rows": rows,
              "server_exit": proc.returncode}
    (out / "result.json").write_text(json.dumps(result, indent=1))
    return result


def run_stream(server: Path, model: str, voice: str, out: Path, port: int, seed: int, repeats: int,
               sample_rate: int) -> dict:
    """A server with the model in streaming mode, S sent `repeats` times as SSE: time to the first audio delta (client),
    the server's ttft_ms, wall and RTF per request, the PCM's sha256, and one NVML read at the end."""
    out.mkdir(parents=True, exist_ok=True)
    cfg = {"host": "127.0.0.1", "port": port, "backend": "cuda", "lazy_load": False, "max_loaded_models": 1,
           "models": [{"id": "fish_audio", "family": "fish_audio", "path": model, "task": "clon", "mode": "streaming"}]}
    (out / "server.json").write_text(json.dumps(cfg))
    log = out / "server.log"
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = ":".join(p for p in [str(server.parent), env.get("LD_LIBRARY_PATH", "")] if p)
    argv = [str(server), "--config", str(out / "server.json"), "--no-ui", "--log", "--log-file", str(log)]
    proc = subprocess.Popen(argv,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(server.parent), env=env)
    rows = []
    gpu = {}
    try:
        url = f"http://127.0.0.1:{port}"
        for _ in range(900):
            try:
                urllib.request.urlopen(url + "/v1/models", timeout=2).read()
                break
            except OSError:
                if proc.poll() is not None:
                    sys.exit(f"server exited with {proc.returncode}; see {log}")
                time.sleep(1)
        for i in range(repeats):
            body = {"model": "fish_audio", "input": S, "voice_ref": str(Path(voice).resolve()),
                    "reference_text": VOICE_TEXT, "seed": seed, "stream": True, "stream_format": "sse",
                    "response_format": "pcm"}
            req = urllib.request.Request(url + "/v1/audio/speech", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            t1 = time.time()
            first = None
            pcm = bytearray()
            server_ttft = None
            with urllib.request.urlopen(req, timeout=None) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:") or line == "data: [DONE]":
                        continue
                    event = json.loads(line[5:])
                    if event.get("type") == "speech.audio.delta":
                        if first is None:
                            first = time.time() - t1
                        pcm += base64.b64decode(event["audio"])
                    elif event.get("type") == "speech.audio.done":
                        server_ttft = (event.get("timing") or {}).get("ttft_ms")
            wall = time.time() - t1
            audio_s = len(pcm) / 2 / sample_rate
            row = {"n": i, "text": "S", "sha256": hashlib.sha256(bytes(pcm)).hexdigest(), "pcm_bytes": len(pcm),
                   "audio_s": round(audio_s, 3), "wall_s": round(wall, 3),
                   "rtf": round(wall / audio_s, 4) if audio_s else None,
                   "ttfa_ms": round(first * 1000, 1) if first is not None else None, "server_ttft_ms": server_ttft}
            rows.append(row)
            print(json.dumps(row), flush=True)
        gpu["end"] = gpu_mib()
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait()
    result = {"mode": "streaming", "server": str(server), "gpu_mib": gpu, "rows": rows, "server_exit": proc.returncode}
    (out / "result.json").write_text(json.dumps(result, indent=1))
    return result


def cmd_run(a) -> None:
    for variant in a.variants.split(","):
        for order in a.orders:
            print(f"=== {variant} {order} {time.strftime('%H:%M:%S')}", flush=True)
            run_order(Path(a.bin_root) / variant / "audiocpp_server", a.model, a.voice, order,
                      Path(a.out) / variant / order.replace(",", ""), a.port, a.seed, a.gpu_read)
        if a.stream:
            print(f"=== {variant} stream x{a.stream} {time.strftime('%H:%M:%S')}", flush=True)
            run_stream(Path(a.bin_root) / variant / "audiocpp_server", a.model, a.voice,
                       Path(a.out) / variant / "stream", a.port, a.seed, a.stream, a.sample_rate)


def cmd_qa(a) -> None:
    import numpy as np
    import soundfile as sf
    import torch  # noqa: F401  (loads the pip CUDA libraries, as a render does before Whisper)
    from faster_whisper import WhisperModel

    from folivox.qa import score, threshold_for
    from folivox.qa.asr import _resample

    path = a.whisper or sorted(glob.glob(WHISPER_GLOB))[-1]
    model = WhisperModel(path, device="cuda", compute_type="float16")
    seen: dict[str, dict] = {}
    for result_file in sorted(Path(a.out).glob("*/*/result.json")):
        res = json.loads(result_file.read_text())
        for row in res["rows"]:
            if row["sha256"] in seen:
                continue
            audio, sr = sf.read(str(result_file.parent / f"{row['n']}-{row['text']}.wav"), dtype="float32")
            audio = np.asarray(audio)
            segs, _ = model.transcribe(_resample(audio, sr), language="en", beam_size=1,
                                       condition_on_previous_text=False, initial_prompt=None, vad_filter=False)
            hyp = " ".join(s.text.strip() for s in segs).strip()
            text = TEXTS[row["text"]]
            sc = score(text, hyp, len(audio) / sr, "en")
            lim = threshold_for(text, 0.10, "en")
            wav = result_file.parent / f"{row['n']}-{row['text']}.wav"
            seen[row["sha256"]] = {"text": row["text"], "file": str(wav),
                                   "audio_s": round(len(audio) / sr, 2), "score": round(float(sc), 4),
                                   "limit": round(float(lim), 4), "pass": bool(sc <= lim), "transcript": hyp}
            print(json.dumps({k: seen[row["sha256"]][k] for k in ("text", "audio_s", "score", "limit", "pass")}),
                  row["sha256"][:12], flush=True)
    (Path(a.out) / "qa.json").write_text(json.dumps(seen, indent=1))


def per_frame(calls: list[dict]) -> dict:
    steps = sum(c.get("step_runs", 0) for c in calls)
    frames = sum(c.get("generated_frames", 0) for c in calls)
    def ms(key: str) -> float:
        return sum(c.get(key, 0.0) for c in calls)
    return {"generate_calls": len(calls), "frames": int(frames), "step_runs": int(steps),
            "slow_step_ms": round(ms("step_graph_ms") / steps, 3) if steps else None,
            "fast_ms_per_frame": round(ms("fast_graph_ms") / frames, 3) if frames else None,
            "graph_build_step_ms": round(ms("graph_build_step_ms"), 1)}


def cmd_summary(a) -> None:
    out: dict = {}
    for root in a.out:
        for result_file in sorted(Path(root).glob("*/*/result.json")):
            res = json.loads(result_file.read_text())
            variant = result_file.parent.parent.name
            v = out.setdefault(variant, {"orders": {}, "calls": [], "requests": []})
            if res.get("mode") == "streaming":
                v.setdefault("stream", []).extend(res["rows"])
                v.setdefault("stream_gpu_mib_end", []).append(res["gpu_mib"].get("end"))
                continue
            v["orders"][res["order"]] = [f"{r['text']}:{r['sha256'][:12]}:{r['bytes']}" for r in res["rows"]]
            for r in res["rows"]:
                v["calls"].extend(r["calls"])
                v["requests"].append({"text": r["text"], "wall_s": r["wall_s"], "audio_s": r["audio_s"],
                                      **per_frame(r["calls"])})
            after = [r.get("gpu_mib_after") for r in res["rows"]]
            v.setdefault("gpu_mib", []).append(res["gpu_mib"] | {"after": after})
    for v in out.values():
        short = {h.split(":")[1] for seq in v["orders"].values() for h in seq if h.startswith("S:")}
        long_ = {h.split(":")[1] for seq in v["orders"].values() for h in seq if h.startswith("L:")}
        v["S_hashes"], v["L_hashes"] = sorted(short), sorted(long_)
        v["reproducible"] = len(short) == 1 and len(long_) == 1
        v["all"] = per_frame(v.pop("calls"))
        for t in ("S", "L"):
            reqs = [r for r in v["requests"] if r["text"] == t]
            if reqs:
                v[f"{t}_wall_s_median"] = statistics.median(r["wall_s"] for r in reqs)
                rtfs = [r["wall_s"] / r["audio_s"] for r in reqs if r["audio_s"]]
                v[f"{t}_rtf_median"] = round(statistics.median(rtfs), 4)
        if v.get("stream"):
            ttfa = [r["ttfa_ms"] for r in v["stream"] if r["ttfa_ms"] is not None]
            v["stream_ttfa_ms_median"] = statistics.median(ttfa)
            v["stream_rtf_median"] = statistics.median(r["rtf"] for r in v["stream"] if r["rtf"])
            v["stream_hashes"] = sorted({r["sha256"][:12] for r in v["stream"]})
    print(json.dumps(out, indent=1))


def main() -> None:
    # timeout(1) stops a turn with SIGTERM: exit through the finally blocks, which stop the servers this started.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--bin-root", required=True)
    r.add_argument("--variants", required=True)
    r.add_argument("--model", required=True)
    r.add_argument("--voice", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--orders", nargs="+", default=["S,L,S", "L,S,S"])
    r.add_argument("--port", type=int, default=18080)
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--gpu-read", choices=["each", "end"], default="each",
                   help="NVML reads: before and after each request, or one at the end of each server's run")
    r.add_argument("--stream", type=int, default=0, help="then S this many times on a streaming-mode server (TTFA)")
    r.add_argument("--sample-rate", type=int, default=44100, help="the model's output rate, for streamed PCM")
    q = sub.add_parser("qa")
    q.add_argument("--out", required=True)
    q.add_argument("--whisper", default="")
    s = sub.add_parser("summary")
    s.add_argument("out", nargs="+")
    a = ap.parse_args()
    {"run": cmd_run, "qa": cmd_qa, "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    main()
