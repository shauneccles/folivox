"""Second-job start with the studio's warm servers (perf-pipeline item 4). Runs inside the perf-warm sandbox with
PYTHONPATH at the code under test, and wires a JobManager and a ClipLane as folivox.ui.app does (no HTTP server).

    bench_warm.py <mode> <label> <runs dir>

warm | cold: two CosyVoice 3 renders in a row (4 then 3 public-domain fragments, QA on, outbox on); cold sets
FOLIVOX_NATIVE_KEEP_WARM=0, so each render process starts its own server, as before. look | nolook: a CosyVoice 3
render, then a Fish S2 render (2 fragments) queued behind it; look starts the S2 server when the first render's last
fragment is kept (ClipLane.lookahead). Measures the second job from JobManager.start to its first fragment
started and to its first fragment kept. Prints one JSON line. The voice is the catalog's first non-bundled English
voice (Fish engines refuse the bundled ones); its name is not printed.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from folivox import voices as catalog
from folivox.book import Block, BlockKind, Book, Section
from folivox.pipeline import RenderOptions
from folivox.tts import native
from folivox.ui import warm
from folivox.ui.cliplane import ClipLane
from folivox.ui.jobs import JobManager


def used_mib():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    try:
        return int(out.split()[0])
    except (ValueError, IndexError):
        return None


def book(title, paras):
    return Book(title=title, authors=["Aesop"], lang="en",
                sections=[Section(title=title, blocks=[Block(BlockKind.PARAGRAPH, p) for p in paras])])


def main(mode, label, runs):
    if mode == "cold":
        os.environ["FOLIVOX_NATIVE_KEEP_WARM"] = "0"
    work = runs / label
    frs = [f["text"] for f in json.load(open("/sb/text/aesop_fragments.json"))["fragments"]]
    if mode in ("look", "nolook"):
        v = next(x for x in catalog.all_voices() if not x.bundled and x.lang == "en")
    else:
        v = catalog.find("en-ben-tucker")

    def opts(name, tts):
        os.environ["FOLIVOX_CHAPTER_OUTBOX"] = str(work / "outbox")
        return RenderOptions(output=work / name / "out.m4b", voice_wav=v.path, voice_text=v.transcript,
                             work_dir=work / name / "w", tts=tts, runtime="native", lang="en", qa=True, outbox=True)

    manager = JobManager()
    lane = ClipLane(work / "data", manager)
    manager.before_start = lane.handoff
    manager.keep_warm = warm.lease
    second_tts = "fish-s2" if mode in ("look", "nolook") else "cosyvoice3"
    o1, o2 = opts("a", "cosyvoice3"), opts("b", second_tts)
    looked = {"calls": []}
    if mode == "look":
        def ahead(job):  # every call: the second job's own end calls it too (it then finds the server warm)
            t = time.time()
            result = lane.lookahead(o2)
            looked["calls"].append({"job": job.book_id, "result": result, "at_s": round(t - looked["t0"], 2),
                                    "seconds": round(time.time() - t, 2)})
        manager.on_gpu_done = ahead

    def run(b, o):
        t0 = time.time()
        looked.setdefault("t0", t0)
        job = manager.start("render", b.title, b, o)
        while job.state == "running":
            time.sleep(0.1)
        if job.state != "done":
            raise SystemExit(f"job {b.title} ended {job.state}: {job.error}")
        first = next(e["t"] for e in job.events if e["type"] == "fragment")
        kept = next(e["t"] for e in job.events if e["type"] == "progress")
        return {"start_to_fragment_s": round(first - t0, 2), "start_to_kept_s": round(kept - t0, 2),
                "start_s": round(t0 - looked["t0"], 2),
                "total_s": round(job.events[-1]["t"] - t0, 2),
                "retakes": max([e.get("retakes", 0) for e in job.events if e["type"] == "progress"] or [0])}

    vram0 = used_mib()
    first = run(book("First", frs[0:4]), o1)
    second = run(book("Second", frs[4:6] if second_tts == "fish-s2" else frs[4:7]), o2)
    servers = [s.spec.family for s in native.servers()]
    vram1 = used_mib()
    lane.close()
    native.shutdown_all()
    looked.pop("t0", None)
    looked = looked if looked["calls"] else None
    print(json.dumps({"label": label, "mode": mode, "first": first, "second": second, "lookahead": looked or None,
                      "servers_after": servers, "vram_start_mib": vram0, "vram_end_mib": vram1}))


if __name__ == "__main__":  # the render processes are spawned: they import this file again and must not run it
    main(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
