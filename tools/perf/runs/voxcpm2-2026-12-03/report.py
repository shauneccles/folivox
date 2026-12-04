#!/usr/bin/env python3
"""report.py WORK_DIR: the VoxCPM2 sandbox renders' QA per voice (VOICE folders made by render.sh): fragments, first pass,
takes, final scores, and for the lines this check is about (the dash and parenthesis fragments and the names) the text
VoxCPM2 was given, the book's text and what Whisper heard. Plus the m4b's size and sample rate."""
import json, sqlite3, subprocess, sys
from pathlib import Path

WATCH = ("(for I had now", "mad", "go—none", "Ahriman")
out = {}
for d in sorted(p for p in Path(sys.argv[1]).iterdir() if p.is_dir()):
    j = d / "work" / "journal.sqlite"
    if not j.exists():
        continue
    db = sqlite3.connect(f"file:{j}?mode=ro", uri=True)
    rows = db.execute("SELECT c.key, c.text, c.source, t.takes, t.score, t.asr, t.duration, t.synth_seconds FROM chunks c "
                      "LEFT JOIN takes t ON t.key = c.key WHERE c.kind != 'pause' ORDER BY c.chapter, c.idx").fetchall()
    done = [r for r in rows if r[3] is not None]
    flags = db.execute("SELECT word, say, score FROM word_flags").fetchall()
    m4b = sorted((d / "out").rglob("*.m4b")) if (d / "out").exists() else []
    probe = None
    if m4b:
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,sample_rate:format=duration,size",
                                "-of", "json", str(m4b[0])], capture_output=True, text=True).stdout
    out[d.name] = {
        "fragments": len(rows), "done": len(done), "first_pass": sum(1 for r in done if r[3] == 1),
        "takes": [r[3] for r in done], "scores": [r[4] for r in done], "audio_s": round(sum(r[6] for r in done), 1),
        "synth_s": round(sum(r[7] for r in done), 1),
        "watched": [{"given": r[1], "book": r[2], "heard": r[5], "takes": r[3], "score": r[4]}
                    for r in rows if any(w in r[2] for w in WATCH)],
        "word_flags": flags, "m4b": [str(p.name) for p in m4b], "probe": json.loads(probe) if probe else None,
    }
print(json.dumps(out, indent=1, ensure_ascii=False))
