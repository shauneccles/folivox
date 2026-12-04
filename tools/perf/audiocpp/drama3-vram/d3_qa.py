"""Drama 3 VRAM line A (2026-12-04), container side: one short public-domain chapter rendered by Folivox's own
pipeline (the `folivox render` CLI, as a studio job runs it: QA standard, 3 takes, device auto, the live image's
audio.cpp server, auto cpu_expert_layers), once per config, and what each render cost.

Configs (NAME:MODE):
  gpu      the live image's Folivox (065a978): Whisper int8_float16 on the card next to Drama 3, as the studio ships it
  cpuN     the branch at /branch/src (PYTHONPATH): Whisper int8 on the CPU with N threads (FOLIVOX_WHISPER_CPU_THREADS)
  noqa     the live image's Folivox with --no-qa: no Whisper at all (the synthesis a deferred QA would leave)
  cpu      the branch with its own default thread count (min(4, logical CPUs - FOLIVOX_NATIVE_THREADS), 0f4707c)
--native-threads N sets the server's FOLIVOX_NATIVE_THREADS (default 12; the studio runs 16). --pronounce FILE passes a
Words-to-check file, so fragments with a listed word also get the phoneme check (wav2vec2, on the CPU next to Drama 3;
the model resolves offline from /mw/wav2vec2-xlsr-53-espeak-cv-ft).

Per config it records the CLI's wall time, the journal (each fragment's synthesis and QA seconds, attempts, score and
transcript; the run's stage timings), the server's per-request TIMING lines (backbone step, tower, codec), the
session options the server was started with (the cpu_expert_layers the sizing landed on, read from its config file
while it runs), the card's used memory before and at its peak (NVML), and keeps each kept take's audio path for the
verdict check (d3_qa_verdicts.py). Nothing of the studio's data is mounted: the book is a public-domain chapter, the
voice the bundled LibriVox en-peter-yearsley, the weights from $BIG_SCRATCH/model-weights.

Usage (inside the gate and the GPU locks, timeout -k 10 540 around it; see turn.py):
    /opt/folivox/bin/python -u /perf/audiocpp/drama3-vram/d3_qa.py --out /sb/results/d3v-qa/t1 g:gpu c4:cpu4
"""
import argparse
import ctypes
import glob
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SB = Path("/sb")
WEIGHTS = Path("/data/share/folivox/engines/drama3-native-q3/weights")
WHISPER = Path("/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/local")
BOOK = HERE / "scandal-ch1.txt"
CONSENT = """[runtime]
inference = "native"

[fish]
allow_bundled_voices = true

[consent.fish-community]
version = "1.0 (2026-10-13)"
sha256 = "733a32442087acbda12ecafe8e71eb8ee5890c89b50ce7ac4ea3777faa3c823e"
accepted_at = "2026-11-18T20:51:33Z"

[consent.fish-research]
version = "2026-03-07"
sha256 = "aa7d9206e9d710590987a3636934f643529c00cd490323594e6206aaa0c32d80"
accepted_at = "2026-11-18T21:57:42Z"
"""
TIMING = re.compile(r"^\[TIMING ts=\S+\] (\S+) ([-0-9.eE+]+)\s*$")


class Nvml:
    class Mem(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint), ("total", ctypes.c_ulonglong), ("reserved", ctypes.c_ulonglong),
                    ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]

    def __init__(self):
        self.lib = ctypes.CDLL("libnvidia-ml.so.1")
        self.lib.nvmlInit_v2()
        self.h = ctypes.c_void_p()
        self.lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.h))

    def mem(self):
        m = self.Mem(version=ctypes.sizeof(self.Mem) | (2 << 24))
        self.lib.nvmlDeviceGetMemoryInfo_v2(self.h, ctypes.byref(m))
        return m.used // 2**20, m.free // 2**20


def setup_env(root: Path) -> None:
    """A data folder whose Drama 3 build counts as installed (its weights are the mounted GGUF), a config with the
    Fish licences accepted and the bundled voices allowed, and a Hugging Face cache where Whisper resolves offline."""
    eng = root / "data" / "folivox" / "engines" / "drama3-native-q3"
    eng.mkdir(parents=True, exist_ok=True)
    if not (eng / "weights").exists():
        (eng / "weights").symlink_to(WEIGHTS)
    from folivox.tts import builds

    b = builds.load().build("drama3-native-q3")
    (eng / "ready.json").write_text(json.dumps({"revision": b.revision}))
    cfg = root / "config" / "folivox"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "config.toml").write_text(CONSENT)
    hub = root / "hf" / "hub" / "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo"
    (hub / "refs").mkdir(parents=True, exist_ok=True)
    (hub / "refs" / "main").write_text("local")
    (hub / "snapshots").mkdir(exist_ok=True)
    if not (hub / "snapshots" / "local").exists():
        (hub / "snapshots" / "local").symlink_to(WHISPER)
    from folivox.qa import phonemes  # the phoneme check's model, at the revision it asks for

    ph = root / "hf" / "hub" / ("models--" + phonemes.MODEL.replace("/", "--"))
    (ph / "snapshots").mkdir(parents=True, exist_ok=True)
    (ph / "refs").mkdir(exist_ok=True)
    (ph / "refs" / "main").write_text(phonemes.REVISION)
    if not (ph / "snapshots" / phonemes.REVISION).exists():
        (ph / "snapshots" / phonemes.REVISION).symlink_to(Path("/mw/wav2vec2-xlsr-53-espeak-cv-ft"))


def server_requests(log: Path) -> list:
    """The server's TIMING lines, one dict per request (a request ends with drama3.generated_frames)."""
    out, cur = [], {}
    if not log.exists():
        return out
    for line in log.read_text("utf-8", "replace").splitlines():
        m = TIMING.match(line)
        if not m:
            continue
        k, v = m.group(1), float(m.group(2))
        cur[k] = cur.get(k, 0) + v if k.endswith("_ms") else v
        if k == "drama3.generated_frames":
            out.append(cur)
            cur = {}
    return out


NATIVE_THREADS = "12"
PRONOUNCE: list[str] = []
DEADLINE = float("inf")  # time.monotonic() after which a render is stopped (--deadline)
MIN_RENDER_S = 260.0  # a config starts only with this much of the deadline left (a render took 178-216 s)


def warm_gguf() -> float:
    """Read the Drama 3 GGUF once so its pages are cached: the CPU expert layers read it through the mapping
    (moe_cpu_expert_mmap), and with the pages evicted by other work a frame took 0.24-0.54 s instead of 0.025 (t5,
    2026-12-04). Returns the read's seconds (a few when cached)."""
    t = time.time()
    with open(sorted(WEIGHTS.glob("*.gguf"))[0], "rb") as fh:
        while fh.read(64 << 20):
            pass
    return round(time.time() - t, 1)


def run_config(name: str, mode: str, out: Path, root: Path, nvml: Nvml) -> dict:
    cdir = out / name
    if cdir.exists():
        shutil.rmtree(cdir)
    cdir.mkdir(parents=True)
    tmp = cdir / "tmp"
    tmp.mkdir()
    env = {**os.environ, "XDG_DATA_HOME": str(root / "data"), "XDG_CONFIG_HOME": str(root / "config"),
           "HF_HOME": str(root / "hf"), "HF_HUB_OFFLINE": "1", "TMPDIR": str(tmp),
           "FOLIVOX_NATIVE_DIR": str(cdir / "native"), "FOLIVOX_WORK_DIR": str(cdir / "work"),
           "FOLIVOX_NATIVE_SERVER": "/opt/audiocpp/bin/audiocpp_server", "FOLIVOX_NATIVE_BACKEND": "cuda",
           "FOLIVOX_NATIVE_THREADS": NATIVE_THREADS}
    env.pop("FOLIVOX_DRAMA3_CPU_EXPERT_LAYERS", None)
    qa = ["--qa"]
    if mode.startswith("cpu"):
        env["PYTHONPATH"] = "/branch/src"
        env.pop("FOLIVOX_WHISPER_CPU_THREADS", None)
        if mode[3:]:
            env["FOLIVOX_WHISPER_CPU_THREADS"] = mode[3:]
    elif mode == "noqa":
        qa = ["--no-qa"]
    elif mode != "gpu":
        raise SystemExit(f"unknown mode {mode}")
    cmd = ["/opt/folivox/bin/folivox", "render", str(BOOK), "--lang", "en", "--tts", "fish-drama3",
           "--voice", "en-peter-yearsley", "-o", str(cdir / "out.m4b"), *qa, "--yes", *PRONOUNCE]
    used0, free0 = nvml.mem()
    res = {"config": name, "mode": mode, "native_threads": NATIVE_THREADS, "cmd": cmd, "used_before_mib": used0, "free_before_mib": free0,
           "started": time.time()}
    peak, server_cfg, stop = [used0], {}, threading.Event()

    def watch():
        while not stop.is_set():
            peak[0] = max(peak[0], nvml.mem()[0])
            if not server_cfg:
                for p in glob.glob(str(tmp / "folivox-native-*" / "server.json")):
                    try:
                        server_cfg.update(json.loads(Path(p).read_text()))
                    except (OSError, ValueError):
                        pass
            stop.wait(0.5)

    th = threading.Thread(target=watch, daemon=True)
    th.start()
    t0 = time.time()
    with (cdir / "render.log").open("w") as log:
        proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        while proc.poll() is None and time.monotonic() < DEADLINE:
            time.sleep(1)
        if proc.poll() is None:
            # the turn's own deadline (2026-12-04): Stop, as Ctrl-C in the CLI. The render finishes the request in
            # flight, closes its engine and its server stops cleanly (native.shutdown_all at exit); never a kill
            # inside a GPU call, which the outer timeout -k 10 540 would be
            res["stopped_at_deadline"] = round(time.time() - t0, 1)
            proc.send_signal(signal.SIGINT)
            print(json.dumps({"config": name, "deadline": "SIGINT sent", "after_s": res["stopped_at_deadline"]}),
                  flush=True)
        rc = proc.wait()
    res["wall_s"] = round(time.time() - t0, 2)
    stop.set()
    th.join(2)
    res.update(rc=rc, peak_used_mib=peak[0], ended=time.time())
    opts = (server_cfg.get("models") or [{}])[0].get("session_options", {})
    res["session_options"] = opts
    res["cpu_expert_layers"] = opts.get("fish_drama3.cpu_expert_layers")
    wd = next(iter((cdir / "work").glob("*.folivox")), None)
    takes = []
    if wd is not None:
        con = sqlite3.connect(wd / "journal.sqlite")
        stages = dict((k, (t, q)) for k, t, q in con.execute("SELECT key, tts_seconds, qa_seconds FROM take_stages"))
        for ch, idx, key, source in con.execute("SELECT chapter, idx, key, source FROM chunks ORDER BY chapter, idx"):
            row = con.execute("SELECT duration, score, asr, takes, synth_seconds FROM takes WHERE key=?",
                              (key,)).fetchone()
            if row is None:
                continue
            dur, sc, hyp, n, synth = row
            tts_s, qa_s = stages.get(key, (None, None))
            takes.append({"chapter": ch, "idx": idx, "key": key, "chars": len(source), "source": source,
                          "audio": str(wd / "audio" / f"{key}.flac"), "duration_s": dur, "score": sc, "asr": hyp,
                          "attempts": n, "wall_since_prev_s": synth, "tts_s": tts_s, "qa_s": qa_s})
        runs = con.execute("SELECT started, ended, state, timings FROM runs ORDER BY id").fetchall()
        res["runs"] = [{"started": a, "ended": b, "state": s, "timings": json.loads(t)} for a, b, s, t in runs]
        audio_files = sorted(p.name for p in (wd / "audio").iterdir())[:3]
        res["audio_names_sample"] = audio_files
    res["takes"] = takes
    res["server_requests"] = server_requests(cdir / "native" / "logs" / "audiocpp_server.log")
    (cdir / "result.json").write_text(json.dumps(res, indent=1))
    reqs = [r for r in res["server_requests"] if r.get("drama3.generated_frames", 0) > 20]
    frames = sum(r.get("drama3.generated_frames", 0) for r in reqs)
    step = sum(r.get("drama3.backbone_step_ms", 0) for r in reqs)
    audio = sum(t["duration_s"] for t in takes)
    print(json.dumps({"config": name, "rc": rc, "wall_s": res["wall_s"], "layers": res["cpu_expert_layers"],
                      "free_before_mib": free0, "peak_used_mib": peak[0], "fragments": len(takes),
                      "attempts": sum(t["attempts"] for t in takes), "audio_s": round(audio, 1),
                      "tts_s": round(sum(t["tts_s"] or 0 for t in takes), 1),
                      "qa_s": round(sum(t["qa_s"] or 0 for t in takes), 1),
                      "step_ms_per_frame": round(step / frames, 2) if frames else None,
                      "requests": len(reqs)}), flush=True)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--native-threads", default="12")
    ap.add_argument("--deadline", type=float, default=420.0,
                    help="seconds from the start after which a render is stopped cleanly and no new one starts")
    ap.add_argument("--pronounce", help="a Words-to-check file for the render (the phoneme check)")
    ap.add_argument("configs", nargs="+", help="NAME:MODE (gpu, cpu, cpuN, noqa)")
    a = ap.parse_args()
    global NATIVE_THREADS, PRONOUNCE
    NATIVE_THREADS = a.native_threads
    PRONOUNCE = ["--pronounce", a.pronounce] if a.pronounce else []
    global DEADLINE
    DEADLINE = time.monotonic() + a.deadline
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    root = SB / "d3v-env"
    setup_env(root)
    nvml = Nvml()
    for c in a.configs:
        name, _, mode = c.partition(":")
        if DEADLINE - time.monotonic() < MIN_RENDER_S:
            print(json.dumps({"config": name, "skipped": "not enough of the deadline left"}), flush=True)
            continue
        print(json.dumps({"config": name, "gguf_read_s": warm_gguf()}), flush=True)
        run_config(name, mode, out, root, nvml)


if __name__ == "__main__":
    main()
