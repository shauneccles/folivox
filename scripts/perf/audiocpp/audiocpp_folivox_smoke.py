"""Folivox engine smoke against an audiocpp_server build (perf hunt, 2026-12-01): the API and the options Folivox's
branches pass, run inside a sandbox container with the image's Python, studio volume read-only.

    python audiocpp_folivox_smoke.py --server /sb/bin/m-main/audiocpp_server --out /sb/results/smoke-main

Checks, each printed as PASS/FAIL with detail:
  1. Fish S2 server starts through folivox.tts.native.Server with the session option fish_audio.reference_cache_slots
     (perf-request-path) and answers GET /v1/models;
  2. a Fish request with options text_chunk_mode=tag_aware, text_chunk_size=600 (expressive-tags) and a leading tag
     returns audio; the same request twice gives identical audio (fixed seed, reference cache hit on the second);
  3. POST /v1/tasks/unload_models {"model_ids": ["fish_audio"]} (perf-pipeline) answers, and the next request still
     returns audio (the server reloads);
  4. CosyVoice 3 server with cosyvoice3.weight_type=f16 (Folivox's default) answers one request.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

VOICE_DIR = Path(os.environ.get("FOLIVOX_PERF_VOICE", "/data/share/folivox/voices/owner"))  # voice.flac + meta.json
S2 = "/data/share/folivox/engines/s2pro-native-q8/weights/Fish-Audio-S2-Pro-GGUF/fish-audio-s2-pro-q8_0.gguf"
CV3 = "/data/share/folivox/native/models/CosyVoice3-GGUF/cosyvoice3-q8_0.gguf"
TEXT = "[whisper] The Fox, finding the grapes out of reach, said they were sour, and went away."
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f": {detail}" if detail else ""), flush=True)


def post(port, path, body, timeout=600):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (loopback)
        return r.status, r.headers.get("Content-Type", ""), r.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ["FOLIVOX_NATIVE_DIR"] = str(out / "native")
    from folivox.tts import fish, native, native_setup

    meta = json.loads((VOICE_DIR / "meta.json").read_text(encoding="utf-8"))
    ref = fish.to_reference_wav(VOICE_DIR / "voice.flac", out / "native" / "refs" / "owner-44k.wav")
    check("server version", True, " | ".join(native_setup.version_text(Path(a.server)).strip().splitlines()[:2]))

    spec = native.Spec(Path(a.server), Path(S2), "cuda", "native", native.env_threads(), family="fish_audio",
                       options=(("fish_audio.reference_cache_slots", 4),))
    srv = native.Server(spec)
    try:
        srv.start()
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/v1/models", timeout=10) as r:  # noqa: S310
            models = json.loads(r.read())
        check("fish S2 start with fish_audio.reference_cache_slots=4, GET /v1/models", True,
              json.dumps(models)[:200])
        body = {"model": "fish_audio", "input": TEXT, "voice_ref": str(ref), "reference_text": meta["transcript"],
                "seed": 7, "response_format": "wav",
                "options": {"text_chunk_mode": "tag_aware", "text_chunk_size": "600"}}
        digests = []
        for i in range(2):
            t0 = time.time()
            status, ctype, data = post(srv.port, "/v1/audio/speech", body)
            digests.append(hashlib.sha256(data).hexdigest()[:16])
            (out / f"s2-tag-{i}.wav").write_bytes(data)
            check(f"fish tag_aware request {i + 1}", status == 200 and data[:4] == b"RIFF",
                  f"HTTP {status}, {ctype}, {len(data)} B, {time.time() - t0:.1f} s, sha {digests[-1]}")
        check("same seed, same audio (second request hits the reference cache)", digests[0] == digests[1],
              " vs ".join(digests))
        status, _, data = post(srv.port, "/v1/tasks/unload_models", {"model_ids": ["fish_audio"]}, timeout=120)
        check("POST /v1/tasks/unload_models", status == 200, data[:200].decode("utf-8", "replace"))
        t0 = time.time()
        status, ctype, data = post(srv.port, "/v1/audio/speech", body)
        check("request after unload (reload)", status == 200 and data[:4] == b"RIFF",
              f"HTTP {status}, {len(data)} B, {time.time() - t0:.1f} s, "
              f"sha {hashlib.sha256(data).hexdigest()[:16]}")
    except Exception as e:  # noqa: BLE001
        check("fish S2 smoke", False, repr(e)[:400])
    finally:
        srv.stop()

    dst = out / "native" / "refs" / "owner-24k.wav"
    if not dst.exists():
        import subprocess
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(VOICE_DIR / "voice.flac"), "-ac", "1",
                        "-ar", "24000", "-c:a", "pcm_s16le", str(dst)], check=True)
    spec = native.Spec(Path(a.server), Path(CV3), "cuda", native.WEIGHT_TYPES["f16"], native.env_threads(),
                       family="cosyvoice3")
    srv = native.Server(spec)
    try:
        srv.start()
        opts = srv.session_options()
        audio, sr = native.speech_request(srv.port, "cosyvoice3", TEXT.replace("[whisper] ", ""), dst,
                                          meta["transcript"], 7, 600)
        check("cosyvoice3 with cosyvoice3.weight_type=f16", len(audio) > sr, f"{len(audio) / sr:.2f} s audio, "
              f"session options {opts}")
    except Exception as e:  # noqa: BLE001
        check("cosyvoice3 smoke", False, repr(e)[:400])
    finally:
        srv.stop()
    failed = [n for n, ok, _ in results if not ok]
    print("SMOKE " + ("PASS" if not failed else "FAIL: " + "; ".join(failed)), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
