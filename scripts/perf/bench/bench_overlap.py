"""Job overlap (perf-pipeline item 5): two renders queued back to back, with overlap on and off. Runs inside the
perf-overlap sandbox with PYTHONPATH at the code under test, and wires a JobManager, a JobQueue and a ClipLane as
folivox.ui.app does (no HTTP server).

    bench_overlap.py <pair>-<on|off> <label> <runs dir>

pair cv: CosyVoice 3 then CosyVoice 3; s2: CosyVoice 3 then Fish S2. The first job reads six public-domain fragments in
two chapters, the second three (cv) or two (s2); QA on, outbox on. off sets FOLIVOX_JOB_OVERLAP=0 (the next job waits
for the first job's process to end, as before). Measures the time from the first job's last fragment kept to the second
job's first fragment (started, and kept), and the wall time from the first submit to both ended. VRAM: NVML read in
this process every 2 s (no nvidia-smi). Prints one JSON line. The voice is the catalog's first non-bundled English voice
(Fish engines refuse the bundled ones); its name is not printed.
"""
import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path


class Nvml:
    """Used memory of GPU 0 from NVML in this process (one init, a read every 2 s)."""

    class Mem(ctypes.Structure):
        _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]

    def __init__(self):
        self.lib = None
        for name in ("libnvidia-ml.so.1", "/usr/lib/wsl/lib/libnvidia-ml.so.1"):
            try:
                self.lib = ctypes.CDLL(name)
                break
            except OSError:
                continue
        self.handle = ctypes.c_void_p()
        if self.lib is None or self.lib.nvmlInit_v2() != 0 or \
                self.lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.handle)) != 0:
            self.lib = None
        self.samples, self._stop = [], threading.Event()

    def used_mib(self):
        if self.lib is None:
            return None
        m = self.Mem()
        if self.lib.nvmlDeviceGetMemoryInfo(self.handle, ctypes.byref(m)) != 0:
            return None
        return round(m.used / 2**20)

    def start(self, t0):
        def loop():
            while not self._stop.wait(2.0):
                self.samples.append((round(time.time() - t0, 1), self.used_mib()))
        threading.Thread(target=loop, daemon=True).start()

    def stop(self):
        self._stop.set()
        if self.lib is not None:
            self.lib.nvmlShutdown()


def main(mode, label, runs):
    pair, onoff = mode.split("-")
    if onoff == "off":
        os.environ["FOLIVOX_JOB_OVERLAP"] = "0"
    from folivox import voices as catalog
    from folivox.book import Block, BlockKind, Book, Section
    from folivox.pipeline import RenderOptions
    from folivox.tts import native
    from folivox.ui import warm
    from folivox.ui.cliplane import ClipLane
    from folivox.ui.jobs import JobManager
    from folivox.ui.queue import JobQueue

    work = runs / label
    os.environ["FOLIVOX_CHAPTER_OUTBOX"] = str(work / "outbox")
    frs = [f["text"] for f in json.load(open("/sb/text/aesop_fragments.json"))["fragments"]]
    v = next(x for x in catalog.all_voices() if not x.bundled and x.lang == "en")

    def book(title, chapters):
        return Book(title=title, authors=["Aesop"], lang="en",
                    sections=[Section(title=f"{title} {i + 1}", blocks=[Block(BlockKind.PARAGRAPH, p) for p in ps])
                              for i, ps in enumerate(chapters)])

    books = {"A": book("First", [frs[0:3], frs[3:6]]),
             "B": book("Second", [frs[6:8]] if pair == "s2" else [frs[6:9]])}
    tts = {"A": "cosyvoice3", "B": "fish-s2" if pair == "s2" else "cosyvoice3"}

    def opts_of(entry):
        return RenderOptions(output=work / entry.label / "out.m4b", voice_wav=v.path, voice_text=v.transcript,
                             work_dir=work / entry.label / "w", tts=entry.payload["tts"], runtime="native", lang="en",
                             qa=True, outbox=True)

    manager = JobManager()
    queue = JobQueue(manager, work / "queue.json")
    lane = ClipLane(work / "data", manager)
    manager.before_start = lane.handoff
    manager.keep_warm = warm.lease
    manager.on_gpu_done = lambda job: lane.lookahead(queue.next_options())
    manager.may_overlap = warm.may_start_beside
    freed = {}

    def on_free(job):
        freed[job.book_id] = time.time()
        queue.wake()
    manager.on_gpu_free = on_free
    manager.on_done = queue.job_done
    started = {}

    def start(entry):
        started[entry.label] = time.time()
        return manager.start("render", entry.book_id, books[entry.label], opts_of(entry))
    queue.register("render", start)
    queue.peeks["render"] = opts_of

    nv = Nvml()
    vram0 = nv.used_mib()
    t0 = time.time()
    nv.start(t0)
    ea = queue.submit("bench", "render", "A", "first", {"tts": tts["A"]})
    eb = queue.submit("bench", "render", "B", "second", {"tts": tts["B"]})
    queue.start()
    end = time.time() + 540
    while time.time() < end:
        es = [queue.get(ea.id), queue.get(eb.id)]
        js = [manager.jobs.get(e.job_id) if e.job_id else None for e in es]
        if all(e.state in ("done", "error", "cancelled") for e in es) and all(j is not None and j.state != "running"
                                                                              for j in js):
            break
        time.sleep(0.1)
    queue.stop()
    ja, jb = js
    for e, j in zip(es, js, strict=True):
        if e.state != "done" or j is None or j.state != "done":
            raise SystemExit(f"job {e.label} ended {e.state}: {j.error if j else e.error}")

    def ev(job, kind):
        return [x["t"] for x in job.events if x["type"] == kind]
    a_kept, b_frag, b_kept = max(ev(ja, "progress")), min(ev(jb, "fragment")), min(ev(jb, "progress"))
    a_end, b_end = ja.events[-1]["t"], jb.events[-1]["t"]
    servers = [s.spec.family for s in native.servers()]
    nv.stop()
    vram = [u for _, u in nv.samples if u is not None]
    lane.close()
    native.shutdown_all()
    rel = lambda t: round(t - t0, 2)  # noqa: E731
    print(json.dumps({
        "label": label, "mode": mode,
        "a_last_kept_to_b_first_fragment_s": round(b_frag - a_kept, 2),
        "a_last_kept_to_b_first_kept_s": round(b_kept - a_kept, 2),
        "wall_s": round(max(a_end, b_end) - t0, 2),
        "a": {"last_kept": rel(a_kept), "gpu_free": rel(freed["first"]) if "first" in freed else None,
              "end": rel(a_end), "tail_s": round(a_end - a_kept, 2),
              "retakes": max([x.get("retakes", 0) for x in ja.events if x["type"] == "progress"] or [0])},
        "b": {"start": rel(started["B"]), "first_fragment": rel(b_frag), "first_kept": rel(b_kept), "end": rel(b_end),
              "retakes": max([x.get("retakes", 0) for x in jb.events if x["type"] == "progress"] or [0])},
        "overlap_s": round(max(0.0, a_end - started["B"]), 2),
        "servers_after": servers, "vram_start_mib": vram0, "vram_peak_mib": max(vram) if vram else None,
        "vram_samples": nv.samples}))


if __name__ == "__main__":  # the render processes are spawned: they import this file again and must not run it
    if len(sys.argv) != 4 or sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(0 if sys.argv[1:2] in (["-h"], ["--help"]) else 2)
    main(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
