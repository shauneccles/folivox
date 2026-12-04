"""S2 batching spike (2026-12-01): run the in-server batch micro-bench of the prototype audio.cpp build.

Usage (in the batch-spike sandbox): python /batch/s2_batch_bench.py --out /sb/results/bb --server /sb/bin/x-batch/audiocpp_server --sizes 1,2,3,4

The prototype (audio.cpp branch spike/s2-batch-bench, patch in docs/perf/2026-12-01/s2-batching/) reads
AUDIOCPP_FISH_BATCH_BENCH=<sizes>: after each request has generated its codes, the server times the slow AR step and
the fast AR frame at each batch size on the request's real KV cache, against its own single-sequence graphs, and
compares the batched outputs with the single-sequence ones bit for bit. This script starts that server the way
Folivox does, sends --fragments Aesop fragments (bundled voice en-peter-yearsley, seed 7) one at a time, and collects
the [BATCHBENCH] lines from the server log into result.json, with NVML GPU memory peaks. Nothing is killed mid-request.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, os.environ.get("PERF_DIR", "/perf/bench"))
import bench_native as bn  # noqa: E402

LINE = re.compile(r"\[BATCHBENCH\] (.*)$")


def parse(line: str) -> dict:
    words = line.split()
    out: dict = {"kind": " ".join(w for w in words if "=" not in w)}
    for w in words:
        if "=" in w:
            k, v = w.split("=", 1)
            out[k] = bn.parse_value(v.split("/")[0]) if "/" not in v else v
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--server", required=True)
    ap.add_argument("--sizes", default="1,2,3,4")
    ap.add_argument("--steps", type=int, default=48)
    ap.add_argument("--fragments", type=int, default=2)
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--whisper", default="none", choices=["none", "float16"],
                    help="keep the studio's QA model on the GPU and transcribe each take, for memory in studio conditions")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ["FOLIVOX_NATIVE_DIR"] = str(out / "native")
    os.environ["AUDIOCPP_FISH_BATCH_BENCH"] = a.sizes
    os.environ["AUDIOCPP_FISH_BATCH_BENCH_STEPS"] = str(a.steps)
    for kv in a.env:
        k, _, v = kv.partition("=")
        os.environ[k] = v
    from folivox import voices
    from folivox.tts import fish, native, native_setup

    entry = next(v for v in voices.bundled() if v.id == "en-peter-yearsley")
    ref = fish.to_reference_wav(entry.path, out / "native" / "refs" / "en-peter-yearsley-44k.wav")
    frags, _ = bn.load_set(None, a.fragments)
    spec = native.Spec(Path(a.server), Path(bn.MODELS["fish-s2"]), "cuda", "native", native.env_threads(),
                       family="fish_audio")
    watch = bn.VramWatch()
    time.sleep(2.5)
    res: dict = {"server": a.server, "sizes": a.sizes, "steps": a.steps, "gpu_mib_start": bn.gpu_mib(),
                 "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "loadavg_start": os.getloadavg(), "requests": []}
    asr = None
    if a.whisper != "none":
        watch.mark("whisper_load")
        asr = bn.whisper_model(a.whisper)
        time.sleep(2.5)
        res["gpu_mib_after_whisper"] = bn.gpu_mib()
    srv = native.Server(spec)
    log = native_setup.log_file()
    try:
        watch.mark("load")
        srv.start()
        pos = log.stat().st_size
        for f in frags:
            watch.mark(f"bench-{f['id']}")
            t0 = time.time()
            audio, sr = native.speech_request(srv.port, "fish_audio", f["text"], ref, entry.transcript, 7, 0)
            with log.open("rb") as fh:
                fh.seek(pos)
                text = fh.read().decode("utf-8", "replace")
                pos = fh.tell()
            if asr is not None:
                watch.mark(f"qa-{f['id']}")
                bn.transcribe(asr, audio, sr)
            lines = [m.group(1) for m in map(LINE.search, text.splitlines()) if m]
            res["requests"].append({"id": f["id"], "wall_s": round(time.time() - t0, 2), "audio_s": round(len(audio) / sr, 2),
                                    "lines": lines, "parsed": [parse(x) for x in lines]})
            print("\n".join(f"{f['id']}: {x}" for x in lines), flush=True)
    finally:
        watch.mark("stopping")
        srv.stop()
        watch.stop()
    res["vram_peak_mib"] = watch.peaks
    (out / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print("SUMMARY " + json.dumps({"vram_peak_mib": watch.peaks, "gpu_mib_start": res["gpu_mib_start"]}), flush=True)


if __name__ == "__main__":
    main()
