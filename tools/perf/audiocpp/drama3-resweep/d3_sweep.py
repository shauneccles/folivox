"""Drama 3 settings re-sweep (2026-12-03), container side: the studio's Drama 3 as shipped (one generation per
fragment of up to 600 characters, max_tokens 1400, codec window 32 with overlap, reuse_prefill, 12 threads) with the
QA's Whisper (int8_float16) resident and checking every take, at one or more CPU-expert layer counts and options.

For each config it starts the live image's server, sends the fragments through /v1/tasks/run (the take's VQ codes
come back with its audio), checks each take with Whisper as the render's QA does, and records the server's per-part
timings, the card's memory (NVML in this process: before the server, after its load, and the peak while it works,
read every 0.5 s) and whether the generation stopped at its budget. Codes and WAVs are compared with the first config
of the run, or with --compare-to.

Usage (inside the gate and the GPU locks, timeout -k 10 540 around it; see d3_turn.py):
    /opt/folivox/bin/python -u /perf/audiocpp/drama3-resweep/d3_sweep.py --out /sb/results/rs-scan --fragments f002 \
        l31:31 l27:27 l23:23
    ... --fragments f001,f002,f003 l25:25 l25ds:25,fish_drama3.device_sampling=true
"""
import argparse
import base64
import glob
import signal
import ctypes
import hashlib
import io
import json
import os
import sys
import threading
import time
import urllib.request
import wave
from pathlib import Path

import numpy as np
import torch  # noqa: F401 — loads the CUDA libraries faster-whisper needs, as a render's process has them

sys.path.insert(0, "/perf/bench")
import bench_native as bn  # noqa: E402

HERE = Path(__file__).resolve().parent
SERVER = Path("/opt/audiocpp/bin/audiocpp_server")
MODEL = Path("/data/share/folivox/engines/drama3-native-q3/weights/drama-3-backbone-8bit-experts-Q3_K_S.gguf")
SEED = 7


class Nvml:
    """One NVML handle for the whole run: used memory of GPU 0 in MiB (the v2 call, as nvidia-smi counts)."""

    class Mem(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint), ("total", ctypes.c_ulonglong), ("reserved", ctypes.c_ulonglong),
                    ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]

    def __init__(self):
        self.lib = ctypes.CDLL("libnvidia-ml.so.1")
        self.lib.nvmlInit_v2()
        self.h = ctypes.c_void_p()
        self.lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.h))

    def used(self) -> int:
        m = self.Mem(version=ctypes.sizeof(self.Mem) | (2 << 24))
        self.lib.nvmlDeviceGetMemoryInfo_v2(self.h, ctypes.byref(m))
        return m.used // 2**20

    def total(self) -> int:
        m = self.Mem(version=ctypes.sizeof(self.Mem) | (2 << 24))
        self.lib.nvmlDeviceGetMemoryInfo_v2(self.h, ctypes.byref(m))
        return m.total // 2**20


class Peak:
    """The highest used memory while it runs, read every 0.5 s."""

    def __init__(self, nvml: Nvml):
        self.nvml, self.max, self._stop = nvml, 0, threading.Event()
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        while not self._stop.is_set():
            self.max = max(self.max, self.nvml.used())
            self._stop.wait(0.5)

    def stop(self) -> int:
        self._stop.set()
        self.t.join(2)
        return self.max


def grid_of(payload):
    if isinstance(payload, list) and payload and all(isinstance(r, list) for r in payload) and \
            all(isinstance(x, int) for r in payload for x in r):
        return payload
    if isinstance(payload, dict):
        for v in payload.values():
            g = grid_of(v)
            if g is not None:
                return g
    if isinstance(payload, list):
        grids = [g for g in (grid_of(v) for v in payload) if g is not None]
        if grids:
            return [sum((g[i] for g in grids), []) for i in range(len(grids[0]))]
    return None


def first_difference(a, b):
    if a == b:
        return None
    for t in range(min(len(a[0]), len(b[0]))):
        for k in range(min(len(a), len(b))):
            if a[k][t] != b[k][t]:
                return {"frame": t, "codebook": k, "frames": [len(a[0]), len(b[0])]}
    return {"frame": min(len(a[0]), len(b[0])), "codebook": None, "frames": [len(a[0]), len(b[0])]}


def run_config(name, layers, extra, frags, out, voice, ref_src, asr, nvml):
    from folivox.tts import fish, native, native_setup

    cdir = out / name
    cdir.mkdir(parents=True, exist_ok=True)
    os.environ["FOLIVOX_NATIVE_DIR"] = str(cdir / "native")
    ref = fish.to_reference_wav(ref_src, cdir / "native" / "refs" / "voice-44k.wav")
    opts = {"fish_drama3.cpu_expert_layers": layers, "fish_drama3.codec_window_frames": 32,
            "fish_drama3.reuse_prefill": True, **extra}
    spec = native.Spec(SERVER, MODEL, "cuda", "native", 12, family="fish_drama3", options=tuple(sorted(opts.items())))
    request_options = native.fish_options("fish_drama3", windowed=True)
    res = {"config": name, "options": opts, "request_options": request_options, "started": time.time(),
           "card_total_mib": nvml.total(), "used_before_server_mib": nvml.used(), "takes": []}
    srv = native.Server(spec)
    log = bn.LogReader(native_setup.log_file())
    t0 = time.time()
    peak = Peak(nvml)
    srv.start()
    res["load_s"] = round(time.time() - t0, 2)
    res["used_after_load_mib"] = nvml.used()
    try:
        native.speech_request(srv.port, "fish_drama3", "Holmes.", ref, voice["transcript"], 1, 300, windowed=True)
        log.read()
        for f in frags:
            pos = native_setup.log_file().stat().st_size
            body = {"model": "fish_drama3", "request": {"text": f["text"], "voice_ref": str(ref),
                                                         "reference_text": voice["transcript"], "seed": SEED,
                                                         "options": request_options}}
            req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/v1/tasks/run", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            fpeak = Peak(nvml)
            t = time.time()
            with urllib.request.urlopen(req, timeout=None) as r:  # noqa: S310 (loopback)
                out_json = json.loads(r.read())
            wall = time.time() - t
            take_peak = fpeak.stop()
            timing = log.read()
            budget = b"generation budget reached" in native_setup.log_file().read_bytes()[pos:]
            wav = base64.b64decode(out_json["audio"])
            (cdir / f"{f['id']}.wav").write_bytes(wav)
            grid = None
            for art in out_json.get("artifacts", []):
                try:
                    grid = grid_of(json.loads(base64.b64decode(art.get("payload", ""))))
                except (ValueError, TypeError):
                    continue
                if grid is not None:
                    break
            (cdir / f"{f['id']}.codes.json").write_text(json.dumps(grid))
            with wave.open(io.BytesIO(wav)) as w:
                sr, n = w.getframerate(), w.getnframes()
                audio = np.frombuffer(w.readframes(n), "<i2").astype(np.float32) / 32768
            tq = time.time()
            hyp = asr.transcribe(audio, sr)
            sc, lim, _ = bn.qa_score(f["text"], hyp, n / sr)  # the "standard" QA level
            row = {"id": f["id"], "chars": len(f["text"]), "wall_s": round(wall, 2), "audio_s": round(n / sr, 3),
                   "rtf": round(wall / (n / sr), 3), "frames": len(grid[0]) if grid else None,
                   "codes_sha": hashlib.sha256(json.dumps(grid).encode()).hexdigest()[:16] if grid else None,
                   "wav_sha": hashlib.sha256(wav).hexdigest()[:16], "budget_reached": budget,
                   "peak_used_mib": take_peak, "qa_s": round(time.time() - tq, 2), "qa_score": round(sc, 4),
                   "qa_pass": sc <= lim, "hyp_end": hyp[-60:],
                   "timing": {k: round(v, 1) for k, v in timing.items() if k.endswith("_ms") or k.endswith("frames")}}
            res["takes"].append(row)
            print(json.dumps({"config": name, **{k: v for k, v in row.items() if k != "timing"},
                              "step_ms": row["timing"].get("drama3.backbone_step_ms"),
                              "tower_ms": row["timing"].get("drama3.tower_ms"),
                              "codec_ms": row["timing"].get("drama3.codec_ms")}), flush=True)
    finally:
        res["peak_used_mib"] = peak.stop()
        srv.stop()
        res["ended"] = time.time()
        (cdir / "result.json").write_text(json.dumps(res, indent=1))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--fragments", required=True, help="ids from fragments-600.json, comma-separated")
    ap.add_argument("--voice", default="en-peter-yearsley", help="a voice bundled with Folivox (public domain)")
    ap.add_argument("--compare-to", help="a config folder of an earlier run")
    ap.add_argument("configs", nargs="+", help="NAME:LAYERS[,option=value...]")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    import folivox
    from folivox.qa.asr import FasterWhisper

    vdir = Path(folivox.__file__).parent / "voices"
    cat = json.loads((vdir / "catalog.json").read_text())
    cat = cat if isinstance(cat, list) else cat.get("voices", list(cat.values()))
    voice = next(v for v in cat if v.get("id") == a.voice)
    data = json.loads((HERE / "fragments-600.json").read_text(encoding="utf-8"))
    by_id = {f["id"]: f for f in data["fragments"]}
    frags = [by_id[i] for i in a.fragments.split(",")]
    nvml = Nvml()
    used0 = nvml.used()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # the turn's timeout: stop the server, keep the results
    asr = FasterWhisper("en", model=sorted(glob.glob(bn.WHISPER_GLOB))[-1], device="cuda")  # int8_float16, as the studio
    asr.transcribe(np.zeros(16000 * 3, np.float32), 16000)  # its first transcription allocates its working memory
    from folivox.tts import native_setup

    studio = native_setup.drama3_options(MODEL, "cuda", None)  # what the studio's own sizing would pick right now
    print(json.dumps({"card_used_before_whisper_mib": used0, "after_whisper_mib": nvml.used(),
                      "whisper": asr.compute_type, "whisper_card_mib": round(asr.card_mib),
                      "studio_sizing_now": dict(studio)}), flush=True)
    results = []
    for c in a.configs:
        name, _, rest = c.partition(":")
        parts = rest.split(",")
        extra = dict(bn.parse_kv(kv) for kv in parts[1:] if kv)
        results.append(run_config(name, int(parts[0]), extra, frags, out, voice, vdir / f"{a.voice}.flac", asr, nvml))
        print(json.dumps({"config": name, "used_before_server_mib": results[-1]["used_before_server_mib"],
                          "used_after_load_mib": results[-1]["used_after_load_mib"],
                          "peak_used_mib": results[-1]["peak_used_mib"], "load_s": results[-1]["load_s"]}), flush=True)
    base_dir = Path(a.compare_to) if a.compare_to else out / results[0]["config"]
    for r in results if a.compare_to else results[1:]:
        for t in r["takes"]:
            g = json.loads((out / r["config"] / f"{t['id']}.codes.json").read_text())
            gb = json.loads((base_dir / f"{t['id']}.codes.json").read_text())
            bw = (base_dir / f"{t['id']}.wav").read_bytes()
            print(json.dumps({"compare": f"{base_dir.name} vs {r['config']}", "id": t["id"],
                              "identical_codes": g == gb,
                              "identical_wav": hashlib.sha256(bw).hexdigest()[:16] == t["wav_sha"],
                              "first_difference": first_difference(gb, g) if g and gb else "no codes"}), flush=True)


if __name__ == "__main__":
    main()
