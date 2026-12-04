"""S2 batching spike (2026-12-01): throughput of Fish S2 with several requests in flight, inside a sandbox container.

Usage (in the batch-spike sandbox): python /batch/s2_concurrency.py --out /sb/results/c2 --server /sb/bin/m-patched/audiocpp_server --servers 1 --concurrency 2

Starts --servers audiocpp_server processes the way Folivox does (native.Server and a Spec; each loads its own copy of
the weights), sends a warm-up clip to each, then the first --fragments Aesop fragments --repeats times from
--concurrency client threads that take the next fragment in order (thread i talks to server i % servers). Same text,
voice (bundled catalog voice en-peter-yearsley, LibriVox public domain) and seed 7 as a sequential run, so the
sha256 of each take can be compared across modes. GPU memory is read through NVML in-process every 2 s (no
nvidia-smi). With --whisper float16 the studio's QA model (faster-whisper large-v3-turbo) is loaded on the GPU first
and every take is transcribed after it is made, as a render does. No request timeouts: a request is never killed.
Writes result.json and the takes of the first pass (wav/) to --out. Reuses bench_native.py from /perf.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, os.environ.get("PERF_DIR", "/perf/bench"))
import bench_native as bn  # noqa: E402

MODEL = bn.MODELS["fish-s2"]
VOICE_ID = "en-peter-yearsley"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--server", required=True)
    ap.add_argument("--servers", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--fragments", type=int, default=6)
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--whisper", default="none", choices=["none", "float16", "int8_float16"])
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--opt", action="append", default=[])
    ap.add_argument("--threads", type=int)
    a = ap.parse_args()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ["FOLIVOX_NATIVE_DIR"] = str(out / "native")
    for kv in a.env:
        k, _, v = kv.partition("=")
        os.environ[k] = v
    from folivox import voices
    from folivox.tts import fish, native

    entry = next(v for v in voices.bundled() if v.id == VOICE_ID)
    ref = fish.to_reference_wav(entry.path, out / "native" / "refs" / f"{VOICE_ID}-44k.wav")
    frags, clip = bn.load_set(None, a.fragments)
    opts = dict(bn.parse_kv(o) for o in a.opt)
    spec = native.Spec(Path(a.server), Path(MODEL), "cuda", "native", a.threads or native.env_threads(),
                       family="fish_audio", options=tuple(sorted(opts.items())))

    watch = bn.VramWatch()
    time.sleep(2.5)
    result: dict = {"servers": a.servers, "concurrency": a.concurrency, "server": a.server, "voice": VOICE_ID,
                    "fragments": [f["id"] for f in frags], "repeats": a.repeats, "whisper": a.whisper,
                    "env": a.env, "opt": a.opt, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "loadavg_start": os.getloadavg(), "gpu_mib_start": bn.gpu_mib()}
    asr = None
    if a.whisper != "none":
        watch.mark("whisper_load")
        asr = bn.whisper_model(a.whisper)
        time.sleep(2.5)
        result["gpu_mib_after_whisper"] = bn.gpu_mib()
    servers = []
    try:
        for i in range(a.servers):
            watch.mark(f"server{i}_load")
            srv = native.Server(spec)
            t0 = time.time()
            srv.start()
            servers.append(srv)
            result.setdefault("load_s", []).append(round(time.time() - t0, 2))
            time.sleep(2.5)
            result.setdefault("gpu_mib_after_server", []).append(bn.gpu_mib())
        watch.mark("warmup")
        for srv in servers:
            native.speech_request(srv.port, "fish_audio", clip["text"], ref, entry.transcript, 1, 0)
        result["gpu_mib_after_warmup"] = bn.gpu_mib()
        jobs = [(rep, f) for rep in range(a.repeats) for f in frags]
        nxt, lock, rows, errors = [0], threading.Lock(), [], []

        def worker(wi: int) -> None:
            srv = servers[wi % len(servers)]
            while True:
                with lock:
                    if nxt[0] >= len(jobs) or errors:
                        return
                    k = nxt[0]
                    nxt[0] += 1
                rep, f = jobs[k]
                t0 = time.time()
                try:
                    audio, sr = native.speech_request(srv.port, "fish_audio", f["text"], ref, entry.transcript, 7, 0)
                except Exception as e:  # noqa: BLE001
                    errors.append(repr(e))
                    return
                t1 = time.time()
                row = {"job": k, "rep": rep, "id": f["id"], "worker": wi, "server": wi % len(servers),
                       "t0": round(t0 - t_start, 3), "t1": round(t1 - t_start, 3), "wall_s": round(t1 - t0, 3),
                       "audio_s": round(len(audio) / sr, 3),
                       "sha256": hashlib.sha256(audio.tobytes()).hexdigest()[:16]}
                if rep == 0:
                    bn.save_wav(out / "wav" / f"{f['id']}.wav", audio, sr)
                if asr is not None:
                    q0 = time.time()
                    hyp = bn.transcribe(asr, audio, sr)
                    row["qa_s"] = round(time.time() - q0, 3)
                    row["score"], row["limit"], row["pass"] = bn.qa_score(f["text"], hyp, len(audio) / sr)
                with lock:
                    rows.append(row)
                print(json.dumps(row), flush=True)

        watch.mark("requests")
        t_start = time.time()
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(a.concurrency)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        total = time.time() - t_start
        result["errors"] = errors
        result["alive_after"] = [s.alive() for s in servers]
    finally:
        watch.mark("stopping")
        for s in servers:
            s.stop()  # every request has returned: the servers are idle here
        watch.stop()
    audio_total = sum(r["audio_s"] for r in rows)
    shas: dict = {}
    for r in rows:
        shas.setdefault(r["id"], set()).add(r["sha256"])
    result.update({
        "rows": sorted(rows, key=lambda r: r["job"]), "total_wall_s": round(total, 2),
        "audio_s": round(audio_total, 2), "rtf": round(total / max(audio_total, 1e-6), 4),
        "fragments_per_min": round(60 * len(rows) / total, 2),
        "audio_min_per_min": round(audio_total / total, 3),
        "latency_s": bn.spread([r["wall_s"] for r in rows]),
        "sha_by_fragment": {k: sorted(v) for k, v in shas.items()},
        "repeats_identical": all(len(v) == 1 for v in shas.values()),
        "vram_peak_mib": watch.peaks, "vram_samples": watch.samples,
    })
    (out / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print("SUMMARY " + json.dumps({k: result[k] for k in (
        "servers", "concurrency", "total_wall_s", "audio_s", "rtf", "fragments_per_min", "latency_s",
        "repeats_identical", "vram_peak_mib", "gpu_mib_start", "errors")}), flush=True)


if __name__ == "__main__":
    main()
