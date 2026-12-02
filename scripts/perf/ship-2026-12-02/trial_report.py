#!/usr/bin/env python3
"""trial_report.py TRIAL_DIR TURNS_DIR: the Drama 3 chapter trial's numbers per render (CONFIG-VOICE folders made by
trial-render.sh): fragments, first-pass QA rate (one take), takes, generations the server logged as cut at the budget,
max_tokens reductions, synthesis time, and the largest Windows shared-memory growth of its turns (wsample.py)."""
import glob, json, re, sqlite3, sys
from pathlib import Path

trial, turns = Path(sys.argv[1]), Path(sys.argv[2])
out = {}
for d in sorted(p for p in trial.iterdir() if p.is_dir()):
    j = d / "work" / "journal.sqlite"
    if not j.exists():
        continue
    db = sqlite3.connect(f"file:{j}?mode=ro", uri=True)
    keys = [r[0] for r in db.execute("SELECT key FROM chunks WHERE kind != 'pause' ORDER BY chapter, idx")]
    takes = {k: (t, s, sy) for k, t, s, sy in db.execute("SELECT key, takes, score, synth_seconds FROM takes")}
    done = [takes[k] for k in keys if k in takes]
    logs = "".join(p.read_text(errors="replace") for p in sorted(d.glob("server.*.log")))
    rends = "".join(p.read_text(errors="replace") for p in sorted(d.glob("render.*.log")))
    growth = [json.loads(Path(f).read_text())["win"].get("shared_growth_mb") for f in sorted(glob.glob(str(turns / f"{d.name}-t*.json")))]
    out[d.name] = {
        "fragments": len(keys), "done": len(done),
        "first_pass": sum(1 for t in done if t[0] == 1), "first_pass_rate": round(sum(1 for t in done if t[0] == 1) / max(1, len(done)), 3),
        "takes_total": sum(t[0] for t in done), "max_takes": max((t[0] for t in done), default=0),
        "synth_s": round(sum(t[2] for t in done), 1),
        "budget_cut_lines": logs.count("generation budget reached"),
        "max_tokens_reduced": len(re.findall(r"max_tokens reduced", logs)),
        "render_flags": len(re.findall(r"(?i)cut at|frame budget", rends)),
        "turns": len(growth), "shared_growth_mb": growth,
    }
print(json.dumps(out, indent=1))
