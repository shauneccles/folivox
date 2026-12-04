"""Turn saved dstack get_logs pages of a trials-audiocpp run back into its results tar (2026-12-02).

    python3 decode_trials_results.py LOGS.txt OUT_DIR     (LOGS.txt: the log lines, in order)

Takes the base64 lines between ==TRIALS-RESULTS-BEGIN ...== and ==TRIALS-RESULTS-END== (the last such block), checks the
tar's size and sha256 against the BEGIN line, and unpacks it into OUT_DIR.
"""
import base64
import gzip
import hashlib
import io
import re
import sys
import tarfile
from pathlib import Path

lines = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines()
begins = [i for i, ln in enumerate(lines) if "==TRIALS-RESULTS-BEGIN" in ln]
if not begins:
    sys.exit("no results block")
b = begins[-1]
m = re.search(r"bytes=(\d+) sha256=([0-9a-f]+)", lines[b])
e = next(i for i in range(b, len(lines)) if "==TRIALS-RESULTS-END==" in lines[i])
blob = "".join(ln.strip() for ln in lines[b + 1:e])
data = gzip.decompress(base64.b64decode(blob))
if len(data) != int(m.group(1)) or hashlib.sha256(data).hexdigest() != m.group(2):
    sys.exit("size or sha256 mismatch")
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
with tarfile.open(fileobj=io.BytesIO(data)) as t:
    t.extractall(out, filter="data")
print(f"ok: {len(data)} bytes into {out}")
