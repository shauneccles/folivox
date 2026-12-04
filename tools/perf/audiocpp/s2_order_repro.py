"""Fish S2: a take depends on the requests before it in the same server (2026-12-01).

Usage: python s2_order_repro.py --server BIN/audiocpp_server --model fish-audio-s2-pro-q8_0.gguf --voice AUDIOCPP/assets/resources/b.wav --out DIR --order S,L,S

Standard library only. Starts one audiocpp_server (fish_audio, task clon, CUDA) with --log, sends the requests in
--order (S = the first sentence of the Gettysburg Address, L = the whole address; both public domain) with seed 7 and
the repository's sample voice assets/resources/b.wav, saves each WAV, prints its sha256, and lists the
fish_audio.ar.profile.graph_build_step_ms lines (a value above 0 means the slow-step graph and its static KV cache
were rebuilt larger for that generate call). Stops the server with SIGTERM once every request has returned.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

S = ("Four score and seven years ago our fathers brought forth on this continent, a new nation, conceived in Liberty, "
     "and dedicated to the proposition that all men are created equal.")
L = (S + " Now we are engaged in a great civil war, testing whether that nation, or any nation so conceived and so "
     "dedicated, can long endure. We are met on a great battle-field of that war. We have come to dedicate a portion of "
     "that field, as a final resting place for those who here gave their lives that that nation might live. It is "
     "altogether fitting and proper that we should do this. But, in a larger sense, we can not dedicate, we can not "
     "consecrate, we can not hallow this ground. The brave men, living and dead, who struggled here, have consecrated "
     "it, far above our poor power to add or detract. The world will little note, nor long remember what we say here, "
     "but it can never forget what they did here. It is for us the living, rather, to be dedicated here to the "
     "unfinished work which they who fought here have thus far so nobly advanced. It is rather for us to be here "
     "dedicated to the great task remaining before us, that from these honored dead we take increased devotion to "
     "that cause for which they gave the last full measure of devotion, that we here highly resolve that these dead "
     "shall not have died in vain, that this nation, under God, shall have a new birth of freedom, and that "
     "government of the people, by the people, for the people, shall not perish from the earth.")
VOICE_TEXT = ("Some call me nature. Others call me Mother Nature. I have been here for over four and a half billion "
              "years.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--voice", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--order", default="S,L,S")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = {"host": "127.0.0.1", "port": a.port, "backend": "cuda", "lazy_load": False, "max_loaded_models": 1,
           "models": [{"id": "fish_audio", "family": "fish_audio", "path": a.model, "task": "clon", "mode": "offline"}]}
    (out / "server.json").write_text(json.dumps(cfg))
    log = out / "server.log"
    proc = subprocess.Popen([a.server, "--config", str(out / "server.json"), "--no-ui", "--log", "--log-file", str(log)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(Path(a.server).parent))
    rows = []
    try:
        url = f"http://127.0.0.1:{a.port}"
        for _ in range(600):
            try:
                urllib.request.urlopen(url + "/v1/models", timeout=2).read()
                break
            except OSError:
                if proc.poll() is not None:
                    sys.exit(f"server exited with {proc.returncode}; see {log}")
                time.sleep(1)
        for i, name in enumerate(a.order.split(",")):
            body = {"model": "fish_audio", "input": {"S": S, "L": L}[name], "voice_ref": str(Path(a.voice).resolve()),
                    "reference_text": VOICE_TEXT, "seed": a.seed, "response_format": "wav"}
            req = urllib.request.Request(url + "/v1/audio/speech", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            t0 = time.time()
            data = urllib.request.urlopen(req, timeout=None).read()
            wav = out / f"{i}-{name}.wav"
            wav.write_bytes(data)
            row = {"n": i, "text": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                   "wall_s": round(time.time() - t0, 2)}
            rows.append(row)
            print(json.dumps(row), flush=True)
    finally:
        proc.send_signal(signal.SIGTERM)  # every request has returned: the server is idle
        proc.wait()
    builds = re.findall(r"graph_build_step_ms ([0-9.]+)", log.read_text(errors="replace"))
    print("graph_build_step_ms per generate call:", builds)
    (out / "result.json").write_text(json.dumps({"order": a.order, "rows": rows, "graph_build_step_ms": builds,
                                                 "server_exit": proc.returncode}, indent=1))


if __name__ == "__main__":
    main()
