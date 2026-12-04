"""VoxCPM2's encoder room on the card, one GPU turn (owner's call, 2026-12-04): audio.cpp's 240,000 against 481,280,
a few requests each. One nvidia-smi sampler runs for the whole turn (never repeated calls); servers are shut down cleanly
before the container exits. Prints one JSON line."""
import dataclasses, hashlib, json, subprocess, time

from folivox import voices
from folivox.tts import native, voxcpm2
from folivox.tts.voice import load_voice

T0 = time.time()
sampler = subprocess.Popen(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-lms", "200"],
                           stdout=subprocess.PIPE, text=True, bufsize=1)
samples = []
import threading
def pump():
    for line in sampler.stdout:
        try:
            samples.append((time.time() - T0, int(line.strip())))
        except ValueError:
            pass
threading.Thread(target=pump, daemon=True).start()
marks = []
def mark(name):
    marks.append((name, round(time.time() - T0, 2)))

def concat(ids, dst, seconds):
    lst = "/tmp/list.txt"
    open(lst, "w").write("".join(f"file '{voices.find(i).path}'\n" for i in ids))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-t", str(seconds),
                    "-ac", "1", "-ar", "24000", dst], check=True)
    return dst

base = voices.find("fr-christiane-jehanne")
refs = {"14.85": load_voice(base.path, base.transcript),
        "16.0": load_voice(concat(["en-peter-yearsley", "en-anna-simon"], "/tmp/r16.wav", 16.0), base.transcript),
        "30.0": load_voice(concat(["en-peter-yearsley", "en-anna-simon", "en-kalynda"], "/tmp/r30.wav", 30.0), base.transcript)}
real = voxcpm2.spec
out = []
try:
    time.sleep(1.0)
    mark("start")
    for room in (voxcpm2.DEFAULT_CAPACITY, voxcpm2.CAPACITY):
        opts = () if room == voxcpm2.DEFAULT_CAPACITY else ((voxcpm2.CAPACITY_OPTION, room),)
        voxcpm2.spec = lambda *a, **k: dataclasses.replace(real(*a, **k), options=opts)
        t = time.time()
        e = voxcpm2.VoxCPM2Engine()
        row = {"capacity": room, "options": list(map(list, e.spec.options)), "load_s": round(time.time() - t, 2), "reads": []}
        mark(f"{room} loaded")
        for name, v in refs.items():
            for n in (1, 2, 3):
                t = time.time()
                try:
                    audio, _ = e.synthesize_audio("Hello there, this is a short line.", v, 7, 1.0)
                    row["reads"].append({"ref_s": name, "n": n, "secs": round(time.time() - t, 3),
                                         "sha": hashlib.sha256(audio.tobytes()).hexdigest()[:16]})
                except Exception as ex:
                    row["reads"].append({"ref_s": name, "n": n, "error": str(ex)[:160]})
                    break
            mark(f"{room} {name}")
        e.close()
        native.shutdown_all()
        time.sleep(1.5)
        mark(f"{room} shut down")
        out.append(row)
finally:
    native.shutdown_all()
    time.sleep(0.5)
    sampler.terminate()
    sampler.wait(timeout=10)
def peak(a, b):
    vals = [m for t, m in samples if a <= t <= b]
    return max(vals) if vals else None
times = dict(marks)
phases = {}
prev = ("start", times.get("start", 0))
for name, t in marks[1:]:
    phases[name] = {"peak_mib": peak(prev[1], t), "end_mib": peak(t - 0.4, t + 0.01)}
    prev = (name, t)
print("CAPGPU " + json.dumps({"rows": out, "baseline_mib": peak(0, times.get("start", 1)), "phases": phases,
                              "samples": len(samples)}))
