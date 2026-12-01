"""One CosyVoice 3 render of 13 public-domain fragments (Aesop, Townsend 1867) in 3 chapters, QA on, outbox on.
Run inside the perf-pipeline sandbox with PYTHONPATH pointing at the code under test. Prints one JSON line."""
import json, os, subprocess, sys, time
from pathlib import Path

from folivox import voices as catalog
from folivox.book import Block, BlockKind, Book, Section
from folivox.journal import Journal
from folivox.pipeline import Events, RenderOptions, render

if len(sys.argv) != 3 or sys.argv[1] in ("-h", "--help"):
    print(__doc__.strip() + "\n\n    bench_render.py LABEL WORK_DIR   (reads /sbw/text/aesop_fragments.json)")
    sys.exit(0 if sys.argv[1:2] in (["-h"], ["--help"]) else 2)
label, work = sys.argv[1], Path(sys.argv[2])
frs = [f["text"] for f in json.load(open("/sbw/text/aesop_fragments.json"))["fragments"]]
parts = [("The Wolf and the Hare", frs[0:4]), ("The Lion and the Mouse", frs[4:7]), ("The Crow and Others", frs[7:10])]
book = Book(title="Fables for the Bench", authors=["Aesop"], lang="en",
            sections=[Section(title=t, blocks=[Block(BlockKind.PARAGRAPH, p) for p in ps]) for t, ps in parts])


class Clock(Events):
    def __init__(self):
        self.t0 = time.time()
        self.marks = []

    def mark(self, what, **kw):
        self.marks.append({"t": round(time.time() - self.t0, 3), "what": what, **kw})

    def stage(self, name, detail=""):
        self.mark("stage", name=name, detail=detail[:60])

    def chunk_started(self, chunk):
        self.mark("start", chapter=chunk.chapter)

    def chunk_done(self, chunk, take, attempts):
        self.mark("done", chapter=chunk.chapter, takes=len(attempts), audio=round(take.duration, 2))

    def warning(self, message):
        self.mark("warning", message=message[:200])


def used_mib():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True,
                         text=True).stdout
    try:
        return int(out.split()[0])
    except (ValueError, IndexError):  # NVML not answering: record nothing rather than fail the run
        return None


v = catalog.find("en-ben-tucker")
os.environ["FOLIVOX_CHAPTER_OUTBOX"] = str(work / "outbox")
opts = RenderOptions(output=work / "out" / "Aesop - Fables for the Bench.m4b", voice_wav=v.path, voice_text=v.transcript,
                     work_dir=work / "w", tts="cosyvoice3", runtime="native", lang="en", qa=True)
ev = Clock()
vram0 = used_mib()
render(book, opts, ev)
total = time.time() - ev.t0
j = Journal(work / "w")
takes = [j.take(c.key) for c in j.chunks()]
starts = [m["t"] for m in ev.marks if m["what"] == "start"]
dones = [m["t"] for m in ev.marks if m["what"] == "done"]
print(json.dumps({"label": label, "total_s": round(total, 2), "first_fragment_s": starts[0], "last_done_s": dones[-1],
                  "loop_s": round(dones[-1] - starts[0], 2), "tail_s": round(total - dones[-1], 2),
                  "fragments": len(takes), "takes": sum(t.takes for t in takes),
                  "audio_s": round(sum(t.duration for t in takes), 2),
                  "scores": [None if t.score is None else round(t.score, 3) for t in takes],
                  "vram_start_mib": vram0, "marks": ev.marks}))
