#!/usr/bin/env python3
"""Smoke render on the live studio after the 2026-12-02 hotfix apply (homelab #1120, fork 6c21184), run on the WSL host
inside the three GPU locks. One render through Folivox's CLI in narrate-folivox-1, as its user, with the chapter outbox
off (nothing reaches abs-deliver), on public-domain text (Aesop, tr. Townsend; tools/perf/bench/aesop_fragments.json),
into /tmp/smoke-hotfix in the container. Samples Windows' GPU shared memory over SSH while it runs (phase1.WinSampler)
and reads the server log's [TIMING] lines and budget warnings the render added.

    ship_hotfix_smoke.py TAG ENGINE FRAGMENT_ID... [--own-voice]

Refuses to start when the dmesg dxg check is not 0 or the studio has an active job. Prints one JSON line.
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench"))
from phase1 import WinSampler  # noqa: E402

LIVE = "narrate-folivox-1"
LOG = "/data/share/folivox/native/logs/audiocpp_server.log"
OUT = "/tmp/smoke-hotfix"
HDR = sys.argv[sys.argv.index("--hdr") + 1] if "--hdr" in sys.argv else None
BRIDGE = r"create_process failed|did not find packet|iospace_region failed"
TIMING = re.compile(r"^\[TIMING ts=\S+\] (\S+) (\S+)\s*$")


def sh(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, check=False, **kw)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if HDR:
        args.remove(HDR)
    tag, engine, ids = args[0], args[1], args[2:]
    own = "--own-voice" in sys.argv
    dm = sh(["sh", "-c", f"dmesg | grep -c -E '{BRIDGE}'"]).stdout.strip()
    if dm != "0":
        sys.exit(f"dmesg dxg check is {dm}, not 0: no GPU work")
    if HDR:
        jobs = json.loads(sh(["curl", "-s", "-H", f"@{HDR}", "http://localhost:8765/api/v2/jobs"]).stdout)["jobs"]
        active = [j["state"] for j in jobs if j["state"] not in {"done", "error", "cancelled", "failed"}]
        if active:
            sys.exit(f"the studio has active jobs: {active}")
    frags = json.loads((HERE.parent / "bench" / "aesop_fragments.json").read_text(encoding="utf-8"))
    texts = {f["id"]: f["text"] for f in [*frags["fragments"], *frags["joined"]]}
    book = "\n\n".join(texts[i] for i in ids) + "\n"
    sh(["docker", "exec", "-u", "1000:1000", LIVE, "mkdir", "-p", OUT])
    subprocess.run(["docker", "exec", "-i", "-u", "1000:1000", LIVE, "sh", "-c", f"cat > {OUT}/{tag}.txt"],
                   input=book, text=True, check=True)
    free = sh(["docker", "exec", LIVE, "python", "-c",
               "from folivox.tts.native_setup import nvidia_free_gb; print(nvidia_free_gb())"]).stdout.strip()
    pos = int(sh(["docker", "exec", LIVE, "stat", "-c", "%s", LOG]).stdout.strip() or 0)
    win = WinSampler(str(Path.home() / ".config/homelab/win-ssh.env"), max_s=1800)
    win.start()
    time.sleep(4)  # a few baseline samples
    cmd = ["docker", "exec", "-u", "1000:1000", "-e", "HOME=/home/folivox", "-e", "FOLIVOX_CHAPTER_OUTBOX=", LIVE,
           "folivox", "render", f"{OUT}/{tag}.txt", "--lang", "en", "--tts", engine, "--voice", "owner",
           "--max-chars", "600", "--verbose", "--cover", "none", "--title", f"smoke {tag}",
           "-o", f"{OUT}/{tag}.m4b", "--work-dir", f"{OUT}/{tag}.folivox", *(["--own-voice"] if own else [])]
    t0 = time.time()
    r = sh(cmd)
    wall = time.time() - t0
    time.sleep(3)
    w = win.stop()
    w.pop("series", None)
    (HERE.parents[2] / "results").mkdir(exist_ok=True)
    size = int(sh(["docker", "exec", LIVE, "stat", "-c", "%s", LOG]).stdout.strip() or 0)
    if size < pos:  # the server rotated its log during the render (d3b, 2026-12-02): read the new one whole
        pos = 0
    tail = sh(["docker", "exec", LIVE, "sh", "-c", f"tail -c +{pos + 1} {LOG}"]).stdout
    timing: dict[str, list] = {}
    for line in tail.splitlines():
        m = TIMING.match(line)
        if m and (m.group(1).endswith("codec_decode_ms") or m.group(1).endswith("ar_generate_ms")
                  or "frames" in m.group(1)):
            timing.setdefault(m.group(1), []).append(m.group(2))
    budget = [l for l in tail.splitlines() if "budget" in l.lower()]
    sh(["docker", "exec", "-u", "1000:1000", LIVE, "ffmpeg", "-y", "-loglevel", "error", "-i", f"{OUT}/{tag}.m4b",
        "-ac", "1", "-ar", "16000", f"{OUT}/{tag}.wav"])
    jq = ("import json, sqlite3; from folivox.pipeline import QA_LEVELS; "
          f"c = sqlite3.connect('file:{OUT}/{tag}.folivox/journal.sqlite?mode=ro', uri=True); "
          "rows = c.execute('select k.key, length(k.text), t.duration, t.score, t.takes, t.asr from chunks k "
          "left join takes t on t.key = k.key order by k.chapter, k.idx').fetchall(); "
          "print(json.dumps({'standard': QA_LEVELS['standard'], 'takes': [dict(key=r[0][:8], chars=r[1], "
          "seconds=r[2], score=r[3], takes=r[4], heard_end=(r[5] or '')[-90:]) for r in rows]}))")
    journal = sh(["docker", "exec", "-u", "1000:1000", LIVE, "python", "-c", jq])
    try:
        qa = json.loads(journal.stdout)
    except ValueError:
        qa = {"error": (journal.stdout + journal.stderr)[-800:]}
    layers = re.findall(r"cpu_expert_layers (\d+)", tail)
    print(json.dumps({"tag": tag, "qa": qa, "cpu_expert_layers": layers, "engine": engine, "fragments": {i: len(texts[i]) for i in ids}, "exit": r.returncode,
                      "wall_s": round(wall, 1), "card_free_gib_at_start": free, "windows": w, "timing": timing, "budget_lines": budget[:5],
                      "render_out": (r.stdout + r.stderr)[-6000:]}))


if __name__ == "__main__":
    main()
