"""Reader identity between two audio.cpp server builds (2026-12-03), container side: the same text without dates, a stock
Folivox voice, a fixed seed, for one family (cosyvoice3, fish_audio, fish_drama3 or voxcpm2), each run a fresh server started
as the studio starts it (the session options Folivox sends, taken here from what the build declares). Order given on the
command line, e.g. live,new,new,live; every run's WAV sha256 and its load and request times are printed and written to
result.json. For fish_audio the runs of one build share one Folivox data dir, so a later run finds the earlier run's
encoded reference on disk (its log lines naming the reference cache are kept).

Usage (inside the gate and the GPU locks, timeout -k 10 540 around it; see turn.py with --script identity.py):
    /opt/folivox/bin/python -u /perf/audiocpp/drama3-cpu/identity.py --out /sb/results/id-s2 --family fish_audio live new new live
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np  # noqa: F401
import torch  # noqa: F401

W3BIN = Path("/w3bin")
TEXT = ("Mr. Sherlock Holmes, who was usually very late in the mornings, save upon those not infrequent occasions when he "
        "was up all night, was seated at the breakfast table. I stood upon the hearth-rug and picked up the stick which "
        "our visitor had left behind him the night before.")
SEED = 7
WEIGHTS = {"cosyvoice3": "/mw/cosyvoice3/cosyvoice3-q8_0.gguf", "fish_audio": "/mw/s2pro-q8/fish-audio-s2-pro-q8_0.gguf",
           "fish_drama3": "/mw/fish-drama3/drama-3-backbone-8bit-experts-Q3_K_S.gguf",
           "voxcpm2": "/mw/voxcpm2/voxcpm2-q8_0.gguf"}


def ref_wav(voice_wav: Path, rate: int, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.is_file():
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice_wav), "-ac", "1", "-ar", str(rate),
                        "-c:a", "pcm_s16le", str(dst)], check=True)
    return dst


def studio_options(family, server, gguf, native_setup):
    """What Folivox sends a {family} server: the sizing, S2's slots, then the newer options the build declares."""
    from folivox.tts import fish  # noqa: F401

    declared = native_setup.declared_session_options(server, family)
    opts = ()
    if family == "fish_drama3":
        opts += native_setup.drama3_options(gguf, "cuda", None)
    elif family == "fish_audio":
        opts += (("fish_audio.reference_cache_slots", 8),)
    if family in ("fish_audio", "fish_drama3"):
        wanted = [(f"{family}.codec_window_frames", 32), (f"{family}.codec_overlap", True)]
        if family == "fish_drama3":
            wanted += [("fish_drama3.reuse_prefill", True), ("fish_drama3.cpu_expert_mmap", True)]
        else:
            wanted.append(("fish_audio.reference_cache_dir", str(native_setup.reference_cache_dir())))
        opts += tuple((k, v) for k, v in wanted if k in declared)
    return opts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--family", required=True, choices=sorted(WEIGHTS))
    ap.add_argument("--voice", default="en-peter-yearsley")
    ap.add_argument("order", nargs="+", help="build directories under /w3bin, in run order")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    import folivox
    from folivox.tts import native, native_setup

    vdir = Path(folivox.__file__).parent / "voices"
    cat = json.loads((vdir / "catalog.json").read_text())
    cat = cat if isinstance(cat, list) else cat.get("voices", list(cat.values()))
    voice = next(v for v in cat if v.get("id") == a.voice)
    voice_wav = next(p for p in (vdir / f"{a.voice}.flac", vdir / f"{a.voice}.wav") if p.exists())
    rate = {"cosyvoice3": 24000}.get(a.family, 44100)
    gguf = Path(WEIGHTS[a.family])
    rows = []
    for n, build in enumerate(a.order):
        os.environ["FOLIVOX_NATIVE_DIR"] = str(out / f"data-{build}")  # shared by the runs of one build
        ref = ref_wav(voice_wav, rate, out / f"ref-{rate}.wav")
        server = W3BIN / build / "audiocpp_server"
        opts = studio_options(a.family, server, gguf, native_setup)
        wt = native.WEIGHT_TYPES["f16"] if a.family == "cosyvoice3" else "native"
        spec = native.Spec(server, gguf, "cuda", wt, 12, family=a.family, options=tuple(sorted(opts)))
        srv = native.Server(spec)
        log = native_setup.log_file()
        pos = log.stat().st_size if log.exists() else 0
        t0 = time.time()
        srv.start()
        load = time.time() - t0
        t1 = time.time()
        try:
            audio, sr = native.speech_request(srv.port, a.family, TEXT, ref, voice["transcript"], SEED, 300,
                                              windowed=a.family == "fish_drama3" and any("codec_window" in k for k, _ in opts))
            wall = time.time() - t1
            wav = audio.tobytes()
        finally:
            srv.stop()
        text = log.read_bytes()[pos:].decode("utf-8", "replace")
        notes = [l.strip()[:200] for l in text.splitlines() if "reference" in l.lower() and "cache" in l.lower()][:6]
        row = {"run": n, "build": build, "family": a.family, "load_s": round(load, 2), "request_s": round(wall, 2),
               "samples": int(audio.shape[-1]), "sr": sr, "wav_sha": hashlib.sha256(wav).hexdigest()[:16],
               "options": [list(o) for o in opts], "cache_log": notes}
        rows.append(row)
        np.save(out / f"{n}-{build}.npy", audio)
        print(json.dumps(row), flush=True)
    (out / "result.json").write_text(json.dumps(rows, indent=1))
    byb = {}
    for r in rows:
        byb.setdefault(r["build"], set()).add(r["wav_sha"])
    print(json.dumps({"family": a.family, "shas": {k: sorted(v) for k, v in byb.items()},
                      "identical": len({s for v in byb.values() for s in v}) == 1}), flush=True)


if __name__ == "__main__":
    main()
