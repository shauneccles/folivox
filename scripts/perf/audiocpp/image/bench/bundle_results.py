"""Print every text result under OUT to stdout between QA-EVAL-RESULTS markers (perf hunt, 2026-12-02), for decode_results.py.

    python3 bundle_results.py OUT

One JSON object {relative path: text} of the .json, .log, .txt, .out and .tsv files under OUT (WAVs left on the box), gzipped and
base64'd, with its size and sha256 on the begin marker; the last complete block in a log wins, so a resent block replaces an earlier.
"""
import base64
import gzip
import hashlib
import json
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
files = {str(p.relative_to(root)): p.read_text(errors="replace") for p in sorted(root.rglob("*"))
         if p.is_file() and p.suffix in (".json", ".log", ".txt", ".out", ".tsv") and p.stat().st_size < 20_000_000}
data = json.dumps(files).encode()
blob = base64.b64encode(gzip.compress(data, mtime=0)).decode()
print(f"==QA-EVAL-RESULTS-BEGIN bytes={len(data)} sha256={hashlib.sha256(data).hexdigest()}==", flush=True)
for i in range(0, len(blob), 76):
    print(blob[i:i + 76])
print("==QA-EVAL-RESULTS-END==", flush=True)
