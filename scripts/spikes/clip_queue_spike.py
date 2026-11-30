"""Words to check, Task 1 spike (2026-11-30): does audio.cpp's server queue a second synthesis request while one runs?

Runs inside the studio's image with the studio stopped. For each engine it starts one server as the studio would,
times a cold load, three warm one-word clips and one 300-character fragment, then sends a clip 0.5 s into a fragment
three times, and once a clip between two fragments. Prints a report and a last line "RESULT {json}".
    python - --voice <voice id> [--engines fish-s2,cosyvoice3,fish-drama3] < clip_queue_spike.py
"""
import argparse
import json
import statistics
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from folivox import config
from folivox import voices as catalog
from folivox.tts import builds, native, native_setup

CLIP = "Ahriman."
FRAGMENT = ("In the lecture he spoke of Ahriman and Lucifer, of the Mystery of Golgotha, and of the way the "
            "Luciferic and Ahrimanic powers pull at every human soul. He asked his listeners to hold the balance "
            "between them, and to look for the Christ in that balance, as the old teachers had done before them.")
BUILDS = {"fish-s2": "s2pro-native-q8", "fish-drama3": "drama3-native-q3"}
LIMIT_MIB, FREE_MIB, TIMEOUT = 11_800, 1_500, 600.0
RANK = {"queue": 0, "retry": 1, "never": 2}


def gpu_mib() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=True).stdout
    return int(out.split()[0])


def spec_for(engine: str) -> native.Spec:
    # TODO(Task 3): switch to the shared spec_for and post in the lane module once it exists (ruling F2).
    """What NativeCosyVoiceEngine.__init__ (native.py:337-350) and FishEngine._start_native (fish.py:180-201) start."""
    o = config.native_options()
    if engine == "cosyvoice3":
        server, be = native_setup.server_path(o["backend"]), native_setup.server_backend(o["backend"])
        return native.Spec(server, native_setup.model_path(o["weights"]), be,
                           native.WEIGHT_TYPES[str(o["weight_type"]).lower()],
                           device=native_setup.choose_device(server, be, o["device"]))
    b = builds.build_for(engine, BUILDS[engine], runtime="native")
    family = "fish_drama3" if b.kind == "drama3" else "fish_audio"
    server = native_setup.own_server_for(family) or native_setup.server_path()
    be = native_setup.server_backend()
    gguf = builds.weights_dir(b) / b.files[0]["path"]
    dev = native_setup.choose_device(server, be, o.get("device"))
    extra = (native_setup.drama3_options(gguf, be, dev, o.get("drama3_cpu_expert_layers"))
             if family == "fish_drama3" else ())
    return native.Spec(server, gguf, be, family=family, device=dev, options=extra)


def post(port: int, family: str, text: str, ref: Path, ref_text: str, seed: int = 1) -> dict:
    """One request as Server.speech sends it (native.py:185-192), without its per-process lock."""
    body = {"model": family, "input": text, "voice_ref": str(ref), "reference_text": ref_text, "seed": seed,
            "response_format": "wav"}
    if family == "cosyvoice3":
        body["options"] = {"template_name": "zero_shot"}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/audio/speech",
                                 json.dumps(body, ensure_ascii=False).encode(), {"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        data, status = e.read(), e.code
    except Exception as e:  # noqa: BLE001 — a reset, a timeout: the verdict reads it
        return {"status": None, "error": f"{type(e).__name__}: {e}", "start": t0, "end": time.time()}
    out = {"status": status, "start": t0, "end": time.time()}
    if status != 200:
        out["error"] = data[:200].decode("utf-8", "replace")
        return out
    try:
        audio, sr = native.decode_wav(data)
        out["audio_s"] = round(len(audio) / sr, 2)
    except Exception as e:  # noqa: BLE001
        out["error"] = f"unreadable audio: {e}"
    return out


def good(r: dict) -> bool:
    return r["status"] == 200 and "error" not in r and r.get("audio_s", 0) >= 0.2


def verdict(runs: list[dict], alive: bool, peak: int) -> str:
    if alive and peak <= LIMIT_MIB and all(good(r["clip"]) and good(r["fragment"]) for r in runs):
        return "queue"
    if alive and peak <= LIMIT_MIB and all(good(r["fragment"]) and (good(r["clip"]) or r["clip"]["status"] in (409, 429, 503))
                                           for r in runs):
        return "retry"
    return "never"


def measure(engine: str, ref: Path, ref_text: str) -> dict:
    spec = spec_for(engine)
    srv, peak, stop = native.Server(spec), [gpu_mib()], threading.Event()
    t0 = time.time()
    srv.start()
    load_s = time.time() - t0

    def watch():
        while not stop.wait(0.2):
            peak.append(gpu_mib())

    threading.Thread(target=watch, daemon=True).start()
    p, fam = srv.port, spec.family
    try:
        post(p, fam, CLIP, ref, ref_text)  # warm-up, not counted
        clips = [post(p, fam, CLIP, ref, ref_text, seed) for seed in (2, 3, 4)]
        frag = post(p, fam, FRAGMENT, ref, ref_text)
        runs = []
        for i in range(3):
            got = {}
            a = threading.Thread(target=lambda: got.update(fragment=post(p, fam, FRAGMENT, ref, ref_text, 10 + i)))
            a.start()
            time.sleep(0.5)
            got["clip"] = post(p, fam, CLIP, ref, ref_text, 20 + i)
            a.join()
            runs.append(got)
        fair: dict = {}
        jobs = [("a", FRAGMENT, 0.0), ("clip", CLIP, 0.5), ("b", FRAGMENT, 1.0)]
        threads = [threading.Thread(target=lambda k=k, t=t, d=d: (time.sleep(d), fair.update({k: post(p, fam, t, ref, ref_text)})))
                   for k, t, d in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        alive = srv.alive() and good(post(p, fam, CLIP, ref, ref_text, 99))
    finally:
        stop.set()
        srv.stop()
    clip_s = statistics.median(c["end"] - c["start"] for c in clips if good(c)) if any(map(good, clips)) else None
    return {"engine": engine, "family": fam, "load_s": round(load_s, 1), "clip_s": clip_s and round(clip_s, 2),
            "fragment_s": round(frag["end"] - frag["start"], 1) if good(frag) else None,
            "runs": [{"fragment": r["fragment"].get("status"), "clip": r["clip"].get("status"),
                      "clip_error": r["clip"].get("error"), "clip_wait_s": round(r["clip"]["end"] - r["clip"]["start"], 1),
                      "clip_after_fragment": r["clip"]["end"] >= r["fragment"]["end"] - 0.05} for r in runs],
            "fifo": bool(fair.get("clip") and fair.get("b") and fair["clip"]["end"] <= fair["b"]["end"]),
            "peak_mib": max(peak), "alive": alive, "verdict": verdict(runs, alive, max(peak))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", help="a voice the owner recorded (see --list-voices)")
    ap.add_argument("--engines", default="fish-s2,cosyvoice3,fish-drama3")
    ap.add_argument("--list-voices", action="store_true")
    a = ap.parse_args()
    if a.list_voices:
        for v in catalog.user():
            print(v.id, "·", v.name)
        return
    release = native_setup.load().release
    print("audio.cpp", release, "·", native_setup.version_text(native_setup.server_path()))
    if release != "v0.9.4":
        raise SystemExit(f"The image pins {release}, not v0.9.4: this spike measures v0.9.4 only.")
    if gpu_mib() > FREE_MIB:
        raise SystemExit("The GPU is in use: stop the studio (or wait for its render) first.")
    v = catalog.find(a.voice or "")
    if v is None:
        raise SystemExit("Name a voice with --voice (see --list-voices).")
    ref = Path(tempfile.mkdtemp()) / "ref.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(v.path), "-ac", "1", "-ar", "24000",
                    "-c:a", "pcm_s16le", str(ref)], check=True)
    results = [measure(e, ref, v.transcript) for e in a.engines.split(",")]
    for r in results:
        print(f"\n{r['engine']} ({r['family']}): load {r['load_s']} s · clip {r['clip_s']} s (warm, median of 3) · "
              f"fragment {r['fragment_s']} s")
        for i, run in enumerate(r["runs"], 1):
            print(f"  run {i}: fragment {run['fragment']} · clip {run['clip']} in {run['clip_wait_s']} s, "
                  f"{'after' if run['clip_after_fragment'] else 'during'} the fragment {run['clip_error'] or ''}")
        print(f"  clip before the next fragment: {'yes' if r['fifo'] else 'no'} · peak {r['peak_mib']:,} MiB · "
              f"server alive after: {'yes' if r['alive'] else 'no'} · verdict {r['verdict']}")
    share = max((r["verdict"] for r in results), key=RANK.__getitem__)
    print("\nSHARE", share)
    print("RESULT " + json.dumps({"release": release, "share": share, "engines": results}))


if __name__ == "__main__":
    main()
