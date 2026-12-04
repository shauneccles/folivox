"""Run a command while sampling Windows' GPU memory counters (Get-Counter over SSH, once a second; phase1.WinSampler),
then append the summary (shared and dedicated usage: first samples, peak, growth) to OUT_JSONL.

    python3 win_wrap.py OUT_JSONL LABEL -- CMD ...
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
from phase1 import WinSampler  # noqa: E402

out, label = Path(sys.argv[1]), sys.argv[2]
cmd = sys.argv[sys.argv.index("--") + 1:]
env = Path.home() / ".config/homelab/win-ssh.env"
w = None
try:
    w = WinSampler(str(env))
    w.start()
except Exception as e:  # noqa: BLE001
    print(f"win sampler not started: {e}", flush=True)
    w = None
t0 = time.time()
rc = subprocess.call(cmd)
summary = None
if w is not None:
    try:
        summary = w.stop()
    except Exception as e:  # noqa: BLE001
        summary = {"error": str(e)}
with out.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps({"label": label, "t0": time.strftime("%FT%TZ", time.gmtime(t0)), "s": round(time.time() - t0, 1),
                         "rc": rc, "win": summary}) + "\n")
print("WIN " + json.dumps(summary)[:600], flush=True)
sys.exit(rc)
