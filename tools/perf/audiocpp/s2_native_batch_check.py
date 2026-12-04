"""Fish S2 native batching (2026-12-03): batched throughput, memory and output quality of an audio.cpp server build.

    python s2_native_batch_check.py run --server DIR/audiocpp_server --model fish-audio-s2-pro-q8_0.gguf \
        --voice AUDIOCPP/assets/resources/b.wav --out OUT [--phases single,b2,b4,chunked] [--repeats 2]
    python s2_native_batch_check.py qa --out OUT [--whisper DIR]   # needs faster-whisper and folivox (the QA score)
    python s2_native_batch_check.py summary OUT [OUT ...]

run: one fresh server per phase (fish_audio, task clon, offline, CUDA, --log), so each phase has its own NVML read at
its end (the server still holds its buffers then; that is the phase's peak). Phases:
  single   each fragment through /v1/audio/speech, one after another (the single-request path);
  b2, b4   the first 2 / all 4 fragments in one POST /v1/tasks/batch; each result's arrival time is kept, so lanes
           that end early show up as early results;
  chunked  a fragment longer than the 200-character chunk size beside a short one, through /v1/tasks/batch.
Each phase runs --repeats times (the first includes graph builds). Fragments are public-domain text (Carroll, Austen,
Dickens, Melville) with the repository's sample voice b.wav and seed 7. No request has a timeout and none is killed;
the server gets SIGTERM once every request has returned. Results: OUT/<phase>/result.json and the WAVs.

qa: transcribes every WAV under OUT with faster-whisper large-v3-turbo (float16) and scores it with Folivox's QA score
against its text (the studio's standard level); writes OUT/qa.json.
"""
from __future__ import annotations

import argparse
import base64
import glob
import hashlib
import json
import os
import signal
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from s2_bucket_check import VOICE_TEXT, WHISPER_GLOB, generate_calls, gpu_mib  # noqa: E402

FRAGMENTS = {
    "carroll": "Alice was beginning to get very tired of sitting by her sister on the bank, and of having nothing to do.",
    "austen": "It is a truth universally acknowledged, that a single man in possession of a good fortune, must be in "
              "want of a wife.",
    "dickens": "It was the best of times, it was the worst of times, it was the age of wisdom, it was the age of "
               "foolishness, it was the epoch of belief, it was the epoch of incredulity.",
    "melville": "Call me Ishmael.",
    "austen_long": "It is a truth universally acknowledged, that a single man in possession of a good fortune, must be "
                   "in want of a wife. However little known the feelings or views of such a man may be on his first "
                   "entering a neighbourhood, this truth is so well fixed in the minds of the surrounding families, "
                   "that he is considered the rightful property of some one or other of their daughters.",
}
PHASES = {
    "single": ["carroll", "austen", "dickens", "melville"],
    "b2": ["carroll", "dickens"],
    "b4": ["carroll", "austen", "dickens", "melville"],
    "chunked": ["austen_long", "melville"],
}


def wav_seconds(data: bytes) -> float:
    sr = int.from_bytes(data[24:28], "little") if len(data) > 44 else 0
    frame_bytes = int.from_bytes(data[22:24], "little") * int.from_bytes(data[34:36], "little") // 8
    return (len(data) - 44) / (frame_bytes * sr) if sr and frame_bytes else 0.0


def start_server(server: Path, model: str, out: Path, port: int):
    cfg = {"host": "127.0.0.1", "port": port, "backend": "cuda", "lazy_load": False, "max_loaded_models": 1,
           "models": [{"id": "fish_audio", "family": "fish_audio", "path": model, "task": "clon", "mode": "offline"}]}
    (out / "server.json").write_text(json.dumps(cfg))
    log = out / "server.log"
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = ":".join(p for p in [str(server.parent), env.get("LD_LIBRARY_PATH", "")] if p)
    argv = [str(server), "--config", str(out / "server.json"), "--no-ui", "--log", "--log-file", str(log)]
    proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(server.parent), env=env)
    url = f"http://127.0.0.1:{port}"
    for _ in range(900):
        try:
            urllib.request.urlopen(url + "/v1/models", timeout=2).read()
            return proc, url, log
        except OSError:
            if proc.poll() is not None:
                sys.exit(f"server exited with {proc.returncode}; see {log}")
            time.sleep(1)
    sys.exit("server did not come up")


def speech(url: str, voice: str, name: str, seed: int) -> tuple[bytes, float]:
    body = {"model": "fish_audio", "input": FRAGMENTS[name], "voice_ref": voice, "reference_text": VOICE_TEXT,
            "seed": seed, "response_format": "wav"}
    req = urllib.request.Request(url + "/v1/audio/speech", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    data = urllib.request.urlopen(req, timeout=None).read()
    return data, time.time() - t0


def batch(url: str, voice: str, names: list[str], seed: int) -> tuple[list[dict], float, dict]:
    reqs = [{"text": FRAGMENTS[n], "voice_ref": voice, "options": {"reference_text": VOICE_TEXT, "seed": str(seed)}}
            for n in names]
    body = {"model": "fish_audio", "requests": reqs}
    req = urllib.request.Request(url + "/v1/tasks/batch", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    results: list[dict] = []
    done: dict = {}
    with urllib.request.urlopen(req, timeout=None) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            event = json.loads(line[5:])
            if event.get("type") == "task.batch.result":
                results.append({"index": event["index"], "at_s": round(time.time() - t0, 3),
                                "wav": base64.b64decode(event["result"]["audio"])})
            elif event.get("type") == "task.batch.done":
                done = event
            elif "error" in event:
                sys.exit(f"batch failed: {event}")
    return results, time.time() - t0, done


def run_phase(phase: str, a) -> dict:
    out = Path(a.out) / phase
    out.mkdir(parents=True, exist_ok=True)
    voice = str(Path(a.voice).resolve())
    names = PHASES[phase]
    proc, url, log = start_server(Path(a.server), a.model, out, a.port)
    runs = []
    try:
        for rep in range(a.repeats):
            if phase == "single":
                rows = []
                wall = 0.0
                for name in names:
                    data, w = speech(url, voice, name, a.seed)
                    wall += w
                    (out / f"r{rep}-{name}.wav").write_bytes(data)
                    rows.append({"name": name, "text": FRAGMENTS[name], "wall_s": round(w, 3),
                                 "audio_s": round(wav_seconds(data), 3), "sha256": hashlib.sha256(data).hexdigest(),
                                 "file": f"r{rep}-{name}.wav"})
                runs.append({"rep": rep, "wall_s": round(wall, 3), "rows": rows})
            else:
                results, wall, done = batch(url, voice, names, a.seed)
                rows = []
                for r in results:
                    name = names[r["index"]]
                    (out / f"r{rep}-{name}.wav").write_bytes(r["wav"])
                    rows.append({"name": name, "text": FRAGMENTS[name], "index": r["index"], "at_s": r["at_s"],
                                 "audio_s": round(wav_seconds(r["wav"]), 3),
                                 "sha256": hashlib.sha256(r["wav"]).hexdigest(), "file": f"r{rep}-{name}.wav"})
                runs.append({"rep": rep, "wall_s": round(wall, 3), "rows": rows, "server_timing": done.get("timing")})
            audio = sum(r["audio_s"] for r in runs[-1]["rows"])
            runs[-1]["audio_s"] = round(audio, 3)
            print(json.dumps({"phase": phase, "rep": rep, "wall_s": runs[-1]["wall_s"], "audio_s": round(audio, 3),
                              "order": [r["name"] for r in runs[-1]["rows"]],
                              "at_s": [r.get("at_s") for r in runs[-1]["rows"]]}), flush=True)
        gpu_end = gpu_mib()
    finally:
        proc.send_signal(signal.SIGTERM)
        proc.wait()
    calls = generate_calls(log.read_text(errors="replace"))
    result = {"phase": phase, "server": a.server, "names": names, "runs": runs, "gpu_mib_end": gpu_end,
              "calls": calls, "server_exit": proc.returncode}
    (out / "result.json").write_text(json.dumps(result, indent=1))
    return result


def cmd_run(a) -> None:
    for phase in a.phases.split(","):
        print(f"=== {phase} {time.strftime('%H:%M:%S')}", flush=True)
        run_phase(phase, a)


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
    for result_file in sorted(Path(a.out).glob("*/result.json")):
        res = json.loads(result_file.read_text())
        for run in res["runs"]:
            for row in run["rows"]:
                if row["sha256"] in seen:
                    continue
                wav = result_file.parent / row["file"]
                audio, sr = sf.read(str(wav), dtype="float32")
                audio = np.asarray(audio)
                segs, _ = model.transcribe(_resample(audio, sr), language="en", beam_size=1,
                                           condition_on_previous_text=False, initial_prompt=None, vad_filter=False)
                hyp = " ".join(s.text.strip() for s in segs).strip()
                sc = score(row["text"], hyp, len(audio) / sr, "en")
                lim = threshold_for(row["text"], 0.10, "en")
                seen[row["sha256"]] = {"phase": res["phase"], "name": row["name"], "file": str(wav),
                                       "audio_s": round(len(audio) / sr, 2), "score": round(float(sc), 4),
                                       "limit": round(float(lim), 4), "pass": bool(sc <= lim), "transcript": hyp}
                print(json.dumps({k: seen[row["sha256"]][k] for k in ("phase", "name", "audio_s", "score", "pass")}),
                      flush=True)
    (Path(a.out) / "qa.json").write_text(json.dumps(seen, indent=1))


def cmd_summary(a) -> None:
    out: dict = {}
    for root in a.out:
        for result_file in sorted(Path(root).glob("*/result.json")):
            res = json.loads(result_file.read_text())
            p = out.setdefault(res["phase"], {"runs": [], "gpu_mib_end": []})
            p["gpu_mib_end"].append(res["gpu_mib_end"])
            for run in res["runs"]:
                p["runs"].append({"rep": run["rep"], "wall_s": run["wall_s"], "audio_s": run["audio_s"],
                                  "rtf": round(run["wall_s"] / run["audio_s"], 4) if run["audio_s"] else None,
                                  "order": [r["name"] for r in run["rows"]],
                                  "at_s": [r.get("at_s") for r in run["rows"]],
                                  "hashes": [r["sha256"][:12] for r in run["rows"]]})
            steps = sum(c.get("step_runs", 0) for c in res["calls"])
            p["slow_step_ms"] = round(sum(c.get("step_graph_ms", 0) for c in res["calls"]) / steps, 3) if steps else None
    for p in out.values():
        later = [r for r in p["runs"] if r["rep"] > 0] or p["runs"]
        p["wall_s_median_after_first"] = statistics.median(r["wall_s"] for r in later)
        p["rtf_median_after_first"] = statistics.median(r["rtf"] for r in later if r["rtf"])
    print(json.dumps(out, indent=1))


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--server", required=True)
    r.add_argument("--model", required=True)
    r.add_argument("--voice", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--phases", default="single,b2,b4,chunked")
    r.add_argument("--repeats", type=int, default=2)
    r.add_argument("--port", type=int, default=18080)
    r.add_argument("--seed", type=int, default=7)
    q = sub.add_parser("qa")
    q.add_argument("--out", required=True)
    q.add_argument("--whisper", default="")
    s = sub.add_parser("summary")
    s.add_argument("out", nargs="+")
    a = ap.parse_args()
    {"run": cmd_run, "qa": cmd_qa, "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    main()
