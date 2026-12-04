"""Cut a public-domain chapter into the fragments the studio would send Drama 3: folivox.pipeline.chunk_options for a
Fish Drama 3 render (max_chars from the CLI's --max-chars, default the pipeline's own), then the chapter planner.
Run with the studio image's Python.

Usage: docker run --rm -v <dir with chapter.txt>:/in:ro -v <scripts/perf>:/perf --entrypoint /opt/folivox/bin/python \
    homelab/folivox:fork /perf/audiocpp/drama3-resweep/make_fragments.py /in/chapter.txt /perf/audiocpp/drama3-resweep/fragments.json [MAX]
"""
import hashlib
import json
import sys
from pathlib import Path

from folivox import readers
from folivox.pipeline import RenderOptions, chunk_options
from folivox.text.chunk import plan_chapter

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
max_chars = int(sys.argv[3]) if len(sys.argv) > 3 else None
opts = RenderOptions(output=Path("x.m4b"), tts="fish-drama3", lang="en", **({"max_chars": max_chars} if max_chars else {}))
copts = chunk_options(opts, None, "en")
book = readers.read_book(src)
frags = []
for ch in book.chapters():
    for c in plan_chapter(ch, copts):
        t = getattr(c, "text", None) or str(c)
        frags.append({"id": f"f{len(frags):03d}", "text": t})
text = src.read_text(encoding="utf-8")
dst.write_text(json.dumps({"made_with": f"folivox chunk_options(fish-drama3, max_chars={copts.max_chars}) + plan_chapter",
                           "chapter_sha256": hashlib.sha256(text.encode()).hexdigest(), "fragments": frags},
                          indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
print(copts.max_chars, len(frags), [len(f["text"]) for f in frags])
