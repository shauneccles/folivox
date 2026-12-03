"""In the sandbox container: does a switch between native readers leave one model on the card? CosyVoice 3 reads a line
and goes idle, the studio's drop_idle(keep=VoxCPM2's spec) stops it before VoxCPM2 starts (as the clip lane and a job
do), VoxCPM2 reads a line, then back. The card's memory is read once at each step."""
import json
import subprocess

from folivox import config, voices
from folivox.tts import native
from folivox.tts.native import NativeCosyVoiceEngine
from folivox.tts.voice import load_voice
from folivox.tts.voxcpm2 import VoxCPM2Engine


def gpu() -> int:
    return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, check=True).stdout.split()[0])


def live() -> list[str]:
    return [s.spec.family for s in native.servers()]


v = voices.find("en-peter-yearsley")
voice = load_voice(v.path, v.transcript)
steps = [{"step": "start", "gpu_mib": gpu(), "servers": live()}]


def read(engine, text):
    audio, _ = engine.synthesize_audio(text, voice, 1, 1.0)
    return round(len(audio) / engine.sample_rate, 2), engine.sample_rate


o = config.native_options()
cv = NativeCosyVoiceEngine(threads=None, **o)
secs, sr = read(cv, "The first reader says this line.")
cv.close()
steps.append({"step": "cosyvoice3 read, idle", "audio_s": secs, "sr": sr, "gpu_mib": gpu(), "servers": live()})
dropped = native.drop_idle(keep=VoxCPM2Engine.native_spec())
steps.append({"step": "drop_idle(keep=voxcpm2)", "dropped": dropped, "gpu_mib": gpu(), "servers": live()})
vx = VoxCPM2Engine(backend=o["backend"], device=o["device"])
secs, sr = read(vx, "The second reader says this line.")
steps.append({"step": "voxcpm2 loaded and read", "audio_s": secs, "sr": sr, "gpu_mib": gpu(), "servers": live()})
vx.close()
dropped = native.drop_idle(keep=cv.spec)
steps.append({"step": "drop_idle(keep=cosyvoice3)", "dropped": dropped, "gpu_mib": gpu(), "servers": live()})
cv2 = NativeCosyVoiceEngine(threads=None, **o)
secs, sr = read(cv2, "The first reader is back.")
steps.append({"step": "cosyvoice3 again", "audio_s": secs, "sr": sr, "gpu_mib": gpu(), "servers": live()})
cv2.close()
native.shutdown_all()
steps.append({"step": "shutdown_all", "gpu_mib": gpu(), "servers": live()})
print("SWITCH " + json.dumps(steps))

import runpy  # noqa: E402

runpy.run_path("/ship/peak.py")  # the same turn: VoxCPM2's card peak for warm.PEAK_MIB
