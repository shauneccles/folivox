"""Spike tool (2026-12-01): it uses the spike's throwaway module, so it runs on branch pron-context-spike; its
results are in docs/superpowers/specs/2026-12-01-pronunciation-in-context-spike.md.

Pronunciation in context spike (2026-12-01): latency of a sentence of the book said with a respelling, through the
real clip lane (ClipLane.prepare/submit, its own native server, its cache), and the cost of finding the word's time
span with Whisper. Public-domain text only (E. M. Berens, Myths and Legends of Ancient Greece and Rome, Project
Gutenberg 22381); stock LibriVox voices. Run inside the spike's sandbox, under the GPU locks:

    python /w/tools/perf/pron/pron_context_bench.py --engine cosyvoice3 --book /sb/books/berens.txt \
        --out /sb/runs/lat-cosyvoice3.json
    python /w/tools/perf/pron/pron_context_bench.py --engine fish-s2 --book /sb/books/berens.txt \
        --out /sb/runs/lat-fish-s2.json

Prints one JSON line per clip and writes them all to --out. The book's sentences are not printed (only their ids and
lengths), and nothing is played.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

VOICE = {"cosyvoice3": "en-wayne-cooke", "fish-s2": "en-peter-yearsley", "fish-drama3": "en-peter-yearsley"}


class Idle:
    """The studio's job manager with nothing running: a clip takes the lane's own server."""
    current = None
    gen_current = None
    jobs: dict = {}

    def busy(self):
        return False

    def gpu_busy(self):
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True, choices=sorted(VOICE))
    ap.add_argument("--book", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--words", default="Persephone,Hephaestus")
    ap.add_argument("--span", default="cpu,cuda", help="devices to time Whisper's word times on ('' for none)")
    a = ap.parse_args()
    out = Path(a.out)
    # narrate-data is read-only here: a native root in the sandbox links its bin and models, and keeps the servers'
    # logs, references and registry (mkdir -p /sb/native-root/{logs,refs,servers}; ln -s .../native/{bin,models})
    os.environ.setdefault("FOLIVOX_NATIVE_DIR", "/sb/native-root")

    from folivox.ui.pron_routes import word_span

    from folivox import voices as catalog
    from folivox.pipeline import RenderOptions
    from folivox.readers import read_book
    from folivox.text import pron_spike as P
    from folivox.tts import native
    from folivox.ui.cliplane import ClipLane, ClipRequest, voice_stamp

    book = read_book(a.book)
    v = catalog.find(VOICE[a.engine])
    work = out.parent / f"lane-{a.engine}-{int(time.time())}"
    opts = RenderOptions(output=work / "x.m4b", voice_wav=v.path, voice_text=v.transcript, work_dir=work / "w",
                         tts=a.engine, runtime="native", lang="en", qa=False)
    lane = ClipLane(work / "data", Idle())
    stamp = voice_stamp(v.path, v.transcript)
    rows = []

    def clip(label, word, say, context=None, **extra):
        req = ClipRequest("bench", "berens", word, say, opts, v.id, stamp, "en", context=context)
        t0 = time.time()
        prep = lane.prepare(req)
        c = lane.submit(req, prep)
        c.done.wait(600)
        s = round(time.time() - t0, 2)
        import soundfile as sf

        info = sf.info(str(c.path)) if c.path else None
        row = {"label": label, "engine": a.engine, "word": word, "say": say, "state": c.state, "error": c.error,
               "seconds": s, "cached": prep.cached is not None, "chars": len(prep.text.text),
               "audio_s": round(info.duration, 2) if info else None, **extra}
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        return c, prep

    made = []
    try:
        for n, word in enumerate(a.words.split(",")):
            found, total = P.uses(book, word, limit=3)
            say = P.choices(word)[0].respell()
            if n == 0:
                c, prep = clip("first play: cold server, as written", word, None, found[0].text, use=found[0].id,
                               uses_total=total)
                made.append((c, prep, word))
            c, prep = clip("warm: sentence 1 with a respelling", word, say, found[0].text, use=found[0].id)
            made.append((c, prep, say))
            for k, u in enumerate(found[1:], 2):
                c, prep = clip(f"warm: sentence {k} with a respelling", word, say, u.text, use=u.id)
                made.append((c, prep, say))
            clip("warm: the word alone with a respelling", word, say)
            clip("cached: sentence 1 again", word, say, found[0].text, use=found[0].id)
    finally:
        lane.close()
        native.shutdown_all()
    spans = []
    for dev in [d for d in a.span.split(",") if d]:
        from folivox.qa.asr import FasterWhisper

        t0 = time.time()
        asr = FasterWhisper("en", device=dev)
        load = round(time.time() - t0, 2)
        for c, prep, said in made:
            if c.path is None:
                continue
            from folivox.text.pronounce import strip_stress

            t0 = time.time()
            sp = word_span(Path(c.path), prep.text.source, strip_stress(said), "en", lambda _l, asr=asr: asr)
            spans.append({"device": dev, "load_s": load, "seconds": round(time.time() - t0, 2), **sp})
            print(json.dumps(spans[-1]), flush=True)
            load = 0
    out.write_text(json.dumps({"clips": rows, "spans": spans}, indent=1, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    main()
