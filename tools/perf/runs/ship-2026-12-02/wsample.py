#!/usr/bin/env python3
"""wsample.py OUT.json -- CMD...: run CMD with phase1's WinSampler (Windows GPU shared memory over SSH, one sample a
second) around it; write the sampler's summary, the exit code and the wall time to OUT.json. sandbox.sh runs it inside
the GPU locks, so the samples cover only this turn."""
import json, os, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import phase1  # noqa: E402

out, cmd = sys.argv[1], sys.argv[sys.argv.index("--") + 1:]
win = phase1.WinSampler(os.path.expanduser("~/.config/homelab/win-ssh.env"), max_s=900)
win.start()
time.sleep(3)
t0 = time.time()
rc = subprocess.call(cmd)
wall = time.time() - t0
summary = win.stop()
Path(out).write_text(json.dumps({"exit": rc, "wall_s": round(wall, 1), "win": summary}, indent=1))
print(f"wsample: exit={rc} wall={wall:.0f}s shared_growth_mb={summary.get('shared_growth_mb')}")
sys.exit(rc)
