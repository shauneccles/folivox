"""Decode what box_owner.sh wrote into a dstack job log: every ==OWNER-TRIAL-BEGIN name bytes=N sha256=H== block,
checked against its size and sha256.

    python3 box_decode.py LOG_TEXT_FILE OUT_DIR
"""
import base64
import hashlib
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
pat = re.compile(r"==OWNER-TRIAL-BEGIN (\S+) bytes=(\d+) sha256=([0-9a-f]{64})==\n(.*?)\n==OWNER-TRIAL-END \1==", re.S)
n = 0
for name, size, sha, body in pat.findall(text):
    data = base64.b64decode("".join(body.split()))
    ok = len(data) == int(size) and hashlib.sha256(data).hexdigest() == sha
    if not ok:
        raise SystemExit(f"{name}: size or sha256 mismatch ({len(data)} bytes)")
    (out / name).write_bytes(data)
    print(name, size, "ok")
    n += 1
if not n:
    raise SystemExit("no blocks found")
