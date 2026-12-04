"""VoxCPM2's encoder room on the CPU backend (no GPU turn: NVRM over its limit on 2026-12-04): the cost of
voxcpm2.audiovae_encoder_sample_capacity 481,280 against audio.cpp's 240,000, and whether a sample that fits reads the
same at both. Prints one JSON line."""
import dataclasses, hashlib, json, subprocess, time

from folivox import voices
from folivox.tts import native, voxcpm2
from folivox.tts.voice import load_voice

def rss_mib():
    out = {}
    for s in native.servers():
        pid = s.proc.pid
        for line in open(f"/proc/{pid}/status"):
            if line.startswith(("VmRSS", "VmHWM")):
                out[line.split(":")[0]] = int(line.split()[1]) // 1024
    return out

def concat(ids, dst, seconds):
    lst = "/tmp/list.txt"
    open(lst, "w").write("".join(f"file '{voices.find(i).path}'\n" for i in ids))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-t", str(seconds),
                    "-ac", "1", "-ar", "24000", dst], check=True)
    return dst

base = voices.find("fr-christiane-jehanne")  # the longest catalog voice, 14.85 s
refs = {"14.85": load_voice(base.path, base.transcript),
        "16.0": load_voice(concat(["en-peter-yearsley", "en-anna-simon"], "/tmp/r16.wav", 16.0), base.transcript),
        "30.0": load_voice(concat(["en-peter-yearsley", "en-anna-simon", "en-kalynda"], "/tmp/r30.wav", 30.0), base.transcript)}
real = voxcpm2.spec
out = []
for room in (voxcpm2.DEFAULT_CAPACITY, voxcpm2.CAPACITY):
    opts = () if room == voxcpm2.DEFAULT_CAPACITY else ((voxcpm2.CAPACITY_OPTION, room),)
    voxcpm2.spec = lambda *a, **k: dataclasses.replace(real(*a, **k), options=opts)
    t0 = time.time()
    e = voxcpm2.VoxCPM2Engine(backend="cpu")
    row = {"capacity": room, "load_s": round(time.time() - t0, 1), "after_load": rss_mib(), "reads": []}
    for name, v in refs.items():
        for n in (1, 2):
            t0 = time.time()
            try:
                audio, _ = e.synthesize_audio("Hello there.", v, 7, 1.0)
                row["reads"].append({"ref_s": name, "n": n, "secs": round(time.time() - t0, 2),
                                     "sha": hashlib.sha256(audio.tobytes()).hexdigest()[:16]})
            except Exception as ex:
                row["reads"].append({"ref_s": name, "n": n, "error": str(ex)[:160]})
                break
    row["after_reads"] = rss_mib()
    e.close()
    native.shutdown_all()
    out.append(row)
print("CAPCPU " + json.dumps(out))
