"""Fish S2 bench in the audiocpp-bench image (perf hunt, 2026-12-02): bench_native.py's fish-s2 run without Folivox.

bench_native.py starts the server through Folivox (native.Server) with the owner's voice from the studio's data volume, neither of
which a rented box has. This starts audiocpp_server the same way (the same server.json, flags and request body, seed 1 for the
warm-up clip and 7 for every take) with a public reference voice, the repo's assets/resources/b.wav and its transcript, and keeps
bench_native.py's own timing, VRAM watch, fragment set and summary (imported from it), so result.json reads the same.

    s2_bench.py --variant main-s2fast --out /work/results/patched [--max-fragments 6] [--repeats 3] [--env K=V]...

  --variant V     a folder name under $AUDIOCPP_ROOT (/opt/audiocpp: V/bin/audiocpp_server), or a path to a server binary
  --model P       the Fish S2 GGUF (default $S2_GGUF, else /models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf;
                  fetch_weights.sh downloads it)
  --voice-ref P   reference WAV (default the source's b.wav), --reference-text T its transcript
  --env K=V       environment for the server only (repeatable), e.g. AUDIOCPP_FISH_DUMP_CODES=/work/results/x/codes.txt
  --threads N     the server's --threads (default: audio.cpp's own)
  --timeout S     per-request HTTP timeout, 0 (default) waits forever

Writes OUT/result.json, the first pass's takes as OUT/wav/<id>.wav (the server's WAV bytes as they came, so a bit-identity check
compares what the engine made) and the server's log as OUT/server.log.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_native import LogReader, VramWatch, load_set, summarise  # noqa: E402

ROOT = Path(os.environ.get("AUDIOCPP_ROOT", "/opt/audiocpp"))
DEFAULT_MODEL = "/models/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf"
REF_WAV = ROOT / "assets" / "resources" / "b.wav"
REF_TEXT = "Some call me nature. Others call me Mother Nature."  # b.wav's words, as upstream's reproduce command gives them
FAMILY = "fish_audio"


def server_path(variant: str) -> Path:
    p = Path(variant)
    if "/" not in variant:
        return ROOT / variant / "bin" / "audiocpp_server"
    return p / "audiocpp_server" if p.is_dir() else p


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, server: Path, model: Path, threads: int | None, env: dict[str, str], log: Path):
        self.server, self.model, self.threads, self.env, self.log = server, model, threads, env, log
        self.port, self.proc = 0, None
        self.tmp = Path(tempfile.mkdtemp(prefix="s2-bench-"))

    def start(self, load_timeout: float = 900.0) -> None:
        self.port = free_port()
        cfg = {"host": "127.0.0.1", "port": self.port, "backend": "cuda", "lazy_load": False, "max_loaded_models": 1,
               "models": [{"id": FAMILY, "family": FAMILY, "path": str(self.model), "task": "clon", "mode": "offline",
                           "session_options": {}}]}
        (self.tmp / "server.json").write_text(json.dumps(cfg), encoding="utf-8")
        cmd = [str(self.server), "--config", str(self.tmp / "server.json"), "--no-ui", "--log", "--log-file", str(self.log)]
        if self.threads:
            cmd += ["--threads", str(self.threads)]
        env = dict(os.environ)
        env["LD_LIBRARY_PATH"] = ":".join(filter(None, [str(self.server.parent), env.get("LD_LIBRARY_PATH")]))
        env.update(self.env)
        out = self.log.open("ab")
        self.proc = subprocess.Popen(cmd, stdout=out, stderr=out, stdin=subprocess.DEVNULL, cwd=str(self.server.parent), env=env)
        out.close()
        deadline = time.time() + load_timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise SystemExit(f"the server stopped while loading (exit {self.proc.returncode}): {self.tail()}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/v1/models", timeout=5) as r:
                    data = json.loads(r.read()).get("data") or []
                if data and all(m.get("loaded", True) for m in data):
                    return
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        raise SystemExit(f"the server did not load in {load_timeout:.0f} s: {self.tail()}")

    def tail(self, n: int = 800) -> str:
        try:
            return self.log.read_text(encoding="utf-8", errors="replace")[-n:]
        except OSError:
            return ""

    def speech(self, text: str, ref: Path, ref_text: str, seed: int, timeout: float) -> bytes:
        body = {"model": FAMILY, "input": text, "voice_ref": str(ref), "reference_text": ref_text, "seed": int(seed),
                "response_format": "wav"}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/audio/speech",
                                     json.dumps(body, ensure_ascii=False).encode("utf-8"), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout or None) as r:
            data = r.read()
        if not data.startswith(b"RIFF"):
            raise SystemExit(f"the server returned no audio: {data[:300].decode('utf-8', 'replace')}")
        return data

    def stop(self) -> None:
        p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            p.terminate()  # between requests: the server is idle here
            try:
                p.wait(30)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(10)


def seconds(wav: bytes) -> float:
    import soundfile as sf

    info = sf.info(io.BytesIO(wav))
    return info.frames / info.samplerate


def version(server: Path) -> list[str]:
    env = dict(os.environ, LD_LIBRARY_PATH=":".join(filter(None, [str(server.parent), os.environ.get("LD_LIBRARY_PATH")])))
    try:
        r = subprocess.run([str(server), "--version"], capture_output=True, text=True, timeout=60, env=env, cwd=str(server.parent))
        return (r.stdout + r.stderr).strip().splitlines()[:2]
    except (OSError, subprocess.SubprocessError) as e:
        return [f"cannot run: {e}"]


def bench(a) -> dict:
    out = Path(a.out)
    (out / "wav").mkdir(parents=True, exist_ok=True)
    server = server_path(a.variant)
    model = Path(a.model)
    if not model.is_file():
        raise SystemExit(f"no model at {model}: run fetch_weights.sh first")
    env = dict(kv.split("=", 1) for kv in a.env)
    log_path = out / "server.log"
    frags, clip = load_set(None, a.max_fragments)
    watch = VramWatch()
    time.sleep(1.0)
    result: dict = {"label": a.label or out.name, "engine": "fish-s2", "variant": a.variant, "server": str(server),
                    "server_version": version(server), "threads": a.threads, "env": a.env, "voice_ref": str(a.voice_ref),
                    "repeats": a.repeats, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "loadavg_start": os.getloadavg()}
    try:
        gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version,clocks.max.sm", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        result["gpu"] = gpu
    except (OSError, subprocess.SubprocessError):
        pass
    watch.mark("server_load")
    srv = Server(server, model, a.threads, env, log_path)
    log = LogReader(log_path)
    t0 = time.time()
    srv.start()
    result["load_s"] = round(time.time() - t0, 2)
    watch.pid = srv.proc.pid if srv.proc is not None else None
    watch.mark("loaded")
    time.sleep(1.0)
    log.read()
    runs = []
    try:
        watch.mark("warmup")
        t0 = time.time()
        srv.speech(clip["text"], a.voice_ref, a.reference_text, 1, a.timeout)
        result["warmup_s"] = round(time.time() - t0, 2)
        log.read()
        watch.mark("requests")
        for rep in range(a.repeats):
            for f in [*frags, clip]:
                t0, ns0 = time.time(), time.time_ns()
                wav = srv.speech(f["text"], a.voice_ref, a.reference_text, 7, a.timeout)
                wall, ns1 = time.time() - t0, time.time_ns()
                row = {"rep": rep, "id": f["id"], "chars": len(f["text"]), "wall_s": round(wall, 3),
                       "audio_s": round(seconds(wav), 3), "t_ns": [ns0, ns1], "timing": log.read(),
                       "host_cpu_busy_pct": watch.cpu_busy_since(t0)}
                if rep == 0:
                    (out / "wav" / f"{f['id']}.wav").write_bytes(wav)
                runs.append(row)
                print(json.dumps({k: row[k] for k in row if k not in ("timing", "t_ns")}), flush=True)
        result["alive_after"] = srv.proc is not None and srv.proc.poll() is None
    finally:
        watch.mark("stopping")
        srv.stop()
        watch.stop()
    result["vram_peak_mib"] = watch.peaks
    result["runs"] = runs
    result["summary"] = summarise(runs)
    (out / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print("SUMMARY " + json.dumps({"label": result["label"], "load_s": result["load_s"], **{
        k: v for k, v in result["summary"].items() if k != "per_fragment_wall_s"}, "vram_peak_mib": watch.peaks}), flush=True)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--variant", required=True)
    ap.add_argument("--model", default=os.environ.get("S2_GGUF", DEFAULT_MODEL))
    ap.add_argument("--voice-ref", type=Path, default=REF_WAV)
    ap.add_argument("--reference-text", default=REF_TEXT)
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--threads", type=int)
    ap.add_argument("--max-fragments", type=int)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=0.0)
    ap.add_argument("--label")
    ap.add_argument("--out", required=True)
    bench(ap.parse_args())


if __name__ == "__main__":
    main()
