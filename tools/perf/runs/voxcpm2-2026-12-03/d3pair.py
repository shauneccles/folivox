"""In the sandbox container: Drama 3's raw output for two fragments at fixed seeds, from the server this image's Folivox
starts for the studio (fish.native_spec of drama3-native-q3: the same session options a render uses). Run in two images,
the same fragment and seed must give the same audio (the expert-bank mapping is output-identical). Prints "PAIR {json}"."""
import hashlib, json, re, tempfile, time
from pathlib import Path

import numpy as np

from folivox import voices
from folivox.tts import builds, fish, native

text = Path("/ship/inputs/d3.txt").read_text(encoding="utf-8")
paras = [p.strip() for p in text.split("\n\n") if len(p.strip()) > 80][:2]
v = voices.find("en-peter-yearsley")
ref = fish.to_reference_wav(v.path, Path(tempfile.mkdtemp()) / "ref.wav")
spec = fish.native_spec(builds.build_for("fish-drama3", "drama3-native-q3", runtime="native"))
srv = native.Server(spec)
t0 = time.time()
srv.start()
load = round(time.time() - t0, 1)
out = {"options": dict(spec.options), "load_s": load, "frags": []}
try:
    for i, p in enumerate(paras):
        t1 = time.time()
        audio, sr = native.speech_request(srv.port, spec.family, p, ref, v.transcript, 1234 + i, 600,
                                          native.is_windowed(spec))
        a = np.asarray(audio, dtype=np.float32)
        out["frags"].append({"chars": len(p), "sr": sr, "samples": int(a.size), "s": round(time.time() - t1, 1),
                             "sha": hashlib.sha256(a.tobytes()).hexdigest()[:16]})
finally:
    srv.stop()
print("PAIR " + json.dumps(out))
