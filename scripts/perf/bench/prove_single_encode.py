"""Old vs new m4b on the same chapters: timing, packets, loudness, chapter marks. Runs in homelab/folivox:fork."""
import hashlib, json, re, subprocess, sys, time
from pathlib import Path
import soundfile as sf
from folivox.audio.assemble import BookMeta, ChapterAudio, build_chapter, write_m4b, aac_seconds
from folivox.outbox import Outbox

ex = Path(sys.argv[1]); raw, sr = sf.read(sys.argv[2], dtype="float32")
meta = BookMeta("Aesop's Fables", "Aesop")

def packets(p):
    return hashlib.sha256(subprocess.run(["ffmpeg","-v","error","-i",str(p),"-map","0:a","-c","copy","-f","data","-"],capture_output=True,check=True).stdout).hexdigest()[:16]

def loud(p):
    e = subprocess.run(["ffmpeg","-hide_banner","-nostats","-i",str(p),"-map","0:a","-af","ebur128=peak=true","-f","null","-"],capture_output=True,text=True).stderr
    s = e[e.rfind("Summary:"):]
    g = lambda k: float(re.search(k + r":\s+(-?[\d.]+)", s).group(1))
    return {"I": g("I"), "LRA": g("LRA"), "TP": g("Peak")}

def chapters_of(p):
    o = json.loads(subprocess.run(["ffprobe","-v","error","-show_chapters","-of","json",str(p)],capture_output=True,text=True).stdout)
    return [round(float(c["start_time"]), 3) for c in o["chapters"]]

res = {}
for name, cuts in (("1ch", [0, len(raw)]), ("3ch", [0, sr * 200, sr * 430, len(raw)])):
    d = ex / name; d.mkdir(exist_ok=True)
    chs = []
    for i in range(len(cuts) - 1):
        seg = d / f"seg{i}.wav"; sf.write(seg, raw[cuts[i]:cuts[i + 1]], sr)
        flac = d / f"{i + 1:03d}.flac"
        chs.append(ChapterAudio(f"Chapter {i + 1}", flac, build_chapter([(seg, 1.0)], flac, sr)))
    box = Outbox.__new__(Outbox); box.meta, box.cover, box.bitrate, box.count = meta, None, "64k", len(chs)
    t = time.time(); m4as = []
    for i, c in enumerate(chs, 1):
        m = d / f"{i:03d}.m4a"; box._encode(i, c, m); m4as.append(m)
    t_outbox = time.time() - t
    t = time.time(); write_m4b(chs, d / "old.m4b", meta); t_old = time.time() - t
    t = time.time(); write_m4b(chs, d / "new.m4b", meta, streams=m4as); t_new = time.time() - t
    joined = hashlib.sha256(b"".join(subprocess.run(["ffmpeg","-v","error","-i",str(m),"-map","0:a","-c","copy","-f","data","-"],capture_output=True,check=True).stdout for m in m4as)).hexdigest()[:16]
    res[name] = {"seconds": {"outbox_aac": round(t_outbox, 2), "m4b_old_encode": round(t_old, 2), "m4b_new_copy": round(t_new, 2)},
                 "packets": {"old": packets(d / "old.m4b"), "new": packets(d / "new.m4b"), "outbox_joined": joined},
                 "loudness": {"old": loud(d / "old.m4b"), "new": loud(d / "new.m4b")},
                 "marks": {"old": chapters_of(d / "old.m4b"), "new": chapters_of(d / "new.m4b"),
                           "flac": [round(sum(c.duration for c in chs[:k]), 3) for k in range(len(chs))]}}
print(json.dumps(res, indent=1))
