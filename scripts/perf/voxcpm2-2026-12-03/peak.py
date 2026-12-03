"""In the sandbox container: VoxCPM2's card peak measured as clip_facts measured the others (scripts/spikes/
clip_queue_spike.py's measure(), copied here as spike.py: the card's used memory every 0.2 s through a cold load, warm
clips, a fragment and clips sent during fragments), with CosyVoice 3 measured the same way in the same turn for
comparison with warm.PEAK_MIB's 4813. Prints "PEAK {json}"."""
import json
import sys

sys.path.insert(0, "/ship")
import spike  # noqa: E402

from folivox import voices  # noqa: E402
from folivox.tts import native  # noqa: E402
from folivox.tts.voice import Voice  # noqa: E402
from folivox.tts.voxcpm2 import VoxCPM2Engine  # noqa: E402

orig = spike.spec_for
spike.spec_for = lambda e: VoxCPM2Engine.native_spec() if e == "voxcpm2" else orig(e)
v = voices.find("en-peter-yearsley")
voice = Voice(v.path, v.transcript, 0.0)
baseline = spike.gpu_mib()
out = {"baseline_mib": baseline}
for engine, ref in (("cosyvoice3", native.reference_wav(voice)), ("voxcpm2", native.reference_wav(voice, 44100))):
    r = spike.measure(engine, ref, v.transcript)
    out[engine] = {k: r[k] for k in ("peak_mib", "load_s", "clip_s", "fragment_s", "alive", "verdict", "fifo")}
    out[engine]["after_mib"] = spike.gpu_mib()
print("PEAK " + json.dumps(out))
