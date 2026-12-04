"""Drama 3 token-identity probe (wave 1 of the Fish backports, 2026-12-02): the parity probe's check for Drama 3.

Starts the studio's audio.cpp server once per variant, with the shipped session options (31 CPU-expert layers, 12
threads) plus the variant's, and sends the phase1 Drama 3 fragments (f02, f05, f08, seed 7) through /v1/tasks/run,
which returns the take's VQ codes (artifact drama3_take) with its audio, in the studio's request shape (tag_aware,
200-character chunks). f02 is sent again with seed 8 right after itself, as a QA retake would be, so
fish_drama3.reuse_prefill has a prompt to reuse. Writes codes, WAVs and per-request server timings to OUT/VARIANT/,
and compares every variant's codes with the first one's: identical, or the first differing frame and codebook.

Usage (in the perf sandbox, the GPU locks held):
    tools/perf/audiocpp/w1_turn.sh codes /perf/audiocpp/d3_codes_probe.py --out /sb/results/w1b-codes base
    tools/perf/audiocpp/w1_turn.sh codes /perf/audiocpp/d3_codes_probe.py --out /sb/results/w1b-codes \
        --compare-to /sb/results/w1b-codes/base reuse:fish_drama3.reuse_prefill=true
    (one variant a turn: a turn is cut at 540 s)
"""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.request
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import bench_native as bn  # noqa: E402

SERVER = "/opt/audiocpp/bin/audiocpp_server"  # the live studio image's build
SHIPPED = {"fish_drama3.cpu_expert_layers": 31}
THREADS = 12
SEQUENCE = [("f02", 7), ("f02", 8), ("f05", 7), ("f08", 7)]
STOP = Path("/sb/tmp/d3_codes_probe.stop")  # touch it to stop between requests (never mid-request)
CHUNK = {"text_chunk_mode": "tag_aware", "text_chunk_size": "200"}  # folivox.tts.native.FISH_SERVER_CHUNK


def grid_of(payload) -> list | None:
    """The VQ grid (codebook rows of frame codes) inside a drama3_take payload, wherever its JSON keeps it."""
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
        if grids:  # several takes (chunks): join them frame-wise per codebook
            return [sum((g[i] for g in grids), []) for i in range(len(grids[0]))]
    return None


def task(port: int, text: str, ref: Path, ref_text: str, seed: int) -> dict:
    body = {"model": "fish_drama3", "request": {"text": text, "voice_ref": str(ref), "reference_text": ref_text,
                                                 "seed": seed, "options": CHUNK}}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/tasks/run", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=None) as r:  # noqa: S310 (loopback)
        return json.loads(r.read())


def first_difference(a: list, b: list) -> dict | None:
    if a == b:
        return None
    frames = min(len(a[0]), len(b[0]))
    for t in range(frames):
        for k in range(min(len(a), len(b))):
            if a[k][t] != b[k][t]:
                return {"frame": t, "codebook": k, "base": a[k][t], "variant": b[k][t], "frames": [len(a[0]), len(b[0])]}
    return {"frame": frames, "codebook": None, "frames": [len(a[0]), len(b[0])]}  # one is a prefix of the other


def run_variant(name: str, extra: dict, out: Path, frags: dict, ref_src) -> dict:
    vdir = out / name
    vdir.mkdir(parents=True, exist_ok=True)
    os.environ["FOLIVOX_NATIVE_DIR"] = str(vdir / "native")
    from folivox.tts import fish, native, native_setup

    ref = fish.to_reference_wav(ref_src.wav, vdir / "native" / "refs" / "owner-44k.wav")
    opts = {**SHIPPED, **extra}
    spec = native.Spec(Path(SERVER), Path(bn.MODELS["fish-drama3"]), "cuda", "native", THREADS, family="fish_drama3",
                       options=tuple(sorted(opts.items())))
    srv = native.Server(spec)
    log = bn.LogReader(native_setup.log_file())
    t0 = time.time()
    srv.start()
    res = {"variant": name, "options": opts, "load_s": round(time.time() - t0, 2), "requests": []}
    try:
        native.speech_request(srv.port, "fish_drama3", "Tortoise.", ref, ref_src.transcript, 1, 0)  # bench's warm-up
        log.read()
        for fid, seed in SEQUENCE:
            if STOP.exists():
                print(json.dumps({"variant": name, "stopped": "stop file"}), flush=True)
                break
            pos = native_setup.log_file().stat().st_size
            t = time.time()
            r = task(srv.port, frags[fid], ref, ref_src.transcript, seed)
            wall = time.time() - t
            timing = log.read()
            trace = native_setup.log_file().read_bytes()[pos:].decode("utf-8", "replace")
            reused = sum(int(x) for x in re.findall(r"drama3\.prefill_reused_rows (\d+)", trace))
            wav = base64.b64decode(r["audio"])
            tag = fid if seed == 7 else f"{fid}-s{seed}"
            (vdir / f"{tag}.wav").write_bytes(wav)
            arts = r.get("artifacts", [])
            grid = None
            for art in arts:
                try:
                    grid = grid_of(json.loads(base64.b64decode(art.get("payload", ""))))
                except (ValueError, TypeError):
                    continue
                if grid is not None:
                    break
            (vdir / f"{tag}.codes.json").write_text(json.dumps(grid))
            with wave.open(io.BytesIO(wav)) as w:
                n = w.getnframes()
            res["requests"].append({
                "id": tag, "seed": seed, "wall_s": round(wall, 2), "samples": n,
                "audio_sha": hashlib.sha256(wav).hexdigest()[:16],
                "codes_sha": hashlib.sha256(json.dumps(grid).encode()).hexdigest()[:16] if grid else None,
                "frames": len(grid[0]) if grid else None, "artifacts": [a.get("id") for a in arts],
                "prefill_reused_rows": reused,
                "timing": {k: round(v, 1) for k, v in timing.items() if k.endswith("_ms") or k.endswith("frames")}})
            print(json.dumps({"variant": name, **res["requests"][-1]}), flush=True)
    finally:
        srv.stop()
    (vdir / "result.json").write_text(json.dumps(res, indent=1))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--sequence", help="fragment:seed,... in place of f02:7,f02:8,f05:7,f08:7")
    ap.add_argument("--compare-to", help="a variant folder of an earlier run (its result.json and codes) as the base")
    ap.add_argument("variants", nargs="+", help="NAME or NAME:option=value[,option=value]")
    a = ap.parse_args()
    out = Path(a.out)
    if a.sequence:
        SEQUENCE[:] = [(f, int(s)) for f, s in (x.split(":") for x in a.sequence.split(","))]
    from folivox.tts.voice import Voice

    meta = json.loads((bn.VOICE_DIR / "meta.json").read_text(encoding="utf-8"))
    voice = Voice(bn.voice_file(), meta["transcript"], 0.0)
    frags = {f["id"]: f["text"] for f in json.loads(bn.FRAGMENTS.read_text(encoding="utf-8"))["fragments"]}
    results = []
    for v in a.variants:
        if STOP.exists():
            break
        name, _, rest = v.partition(":")
        extra = dict(bn.parse_kv(kv) for kv in rest.split(",") if kv)
        results.append(run_variant(name, extra, out, frags, voice))
    if a.compare_to:
        base_dir = Path(a.compare_to)
        base = json.loads((base_dir / "result.json").read_text())
        others = results
    else:
        base, others = results[0], results[1:]
        base_dir = out / base["variant"]
    for r in others:
        for rq, bq in zip(r["requests"], base["requests"], strict=False):
            g = json.loads((out / r["variant"] / f"{rq['id']}.codes.json").read_text())
            gb = json.loads((base_dir / f"{bq['id']}.codes.json").read_text())
            diff = first_difference(gb, g) if g and gb else "no codes"
            print(json.dumps({"compare": f"{base['variant']} vs {r['variant']}", "id": rq["id"],
                              "identical_codes": diff is None, "identical_audio": rq["audio_sha"] == bq["audio_sha"],
                              "first_difference": diff}), flush=True)


if __name__ == "__main__":
    main()
