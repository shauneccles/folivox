"""Model trials 2026-12-02: the shared inputs, made with Folivox's own reader and fragmenting (xall).

    $XALL/.venv/bin/python make_inputs.py INPUTS_DIR      (XALL: a checkout of Folivox xall c742149)

Reads INPUTS_DIR/chapter.txt (A Scandal in Bohemia, part I, opening 27 paragraphs; Project Gutenberg #1661) with
folivox.readers.read_book, plans its fragments with folivox.text.chunk.plan_chapter as a render does for an English
book on a local engine (max 300 characters), and writes INPUTS_DIR/fragments.json. The 300-character speed passage is
the longest run of whole sentences of one paragraph that stays within 300 characters, from the same fragments' text.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from folivox.readers import read_book
from folivox.text.chunk import ChunkOptions, plan_chapter


def main() -> int:
    d = Path(sys.argv[1])
    src = d / "chapter.txt"
    book = read_book(src)
    chapters = list(book.chapters())
    if not chapters:
        raise SystemExit("no chapter read")
    ch = chapters[0]
    opts = ChunkOptions(lang="en", max_chars=300)
    chunks = plan_chapter(ch, opts)
    frags = [{"id": f"f{c.index:03d}", "index": c.index, "text": c.text, "source": c.source,
              "pause_after": c.pause_after, "kind": c.kind} for c in chunks]
    # speed passage: the fragment closest to 300 characters (the studio never sends more)
    speed = max(frags, key=lambda f: (len(f["text"]), -f["index"]))
    out = {"made_with": "folivox xall c742149: readers.read_book + text.chunk.plan_chapter(ChunkOptions(lang='en', "
                        "max_chars=300))",
           "chapter_sha256": hashlib.sha256(src.read_bytes()).hexdigest(), "chapter_title": ch.title,
           "headings": ch.headings, "chars": sum(len(f["text"]) for f in frags),
           "words": sum(len(f["source"].split()) for f in frags), "fragments": frags,
           "speed": {"id": "speed", "text": speed["text"], "source": speed["source"], "from": speed["id"]}}
    (d / "fragments.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (d / "speed-300.txt").write_text(speed["source"] + "\n", encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("chapter_title", "headings", "chars", "words")}),
          len(frags), "fragments; speed", speed["id"], len(speed["text"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
