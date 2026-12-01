"""The results of a qa-eval dstack run (qa-eval.dstack.yml), back from its logs: the lines between the QA-EVAL-RESULTS
markers are base64 of the gzipped results JSON, and the begin marker carries its size and sha256.

    python scripts/perf/dstack/decode_results.py LOGS --out results.json

LOGS is the run's log as text, or the dstack MCP's get_logs answers saved as JSON (one answer, or a list of them, each
with "lines"), in order. Every page must be there: a missing one fails the checksum.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import re
import sys
import zlib
from pathlib import Path

BEGIN = re.compile(r"==QA-EVAL-RESULTS-BEGIN bytes=(\d+) sha256=([0-9a-f]{64})==")
END = "==QA-EVAL-RESULTS-END=="


def log_lines(text: str) -> list[str]:
    """The log's lines, from plain text or from saved get_logs answers."""
    try:
        pages = json.loads(text)
    except json.JSONDecodeError:
        return text.splitlines()
    # Each entry is a raw chunk of the run's output, which may end or start mid-line: joined before splitting.
    chunks = [str(chunk) for page in (pages if isinstance(pages, list) else [pages]) for chunk in page["lines"]]
    return ("".join(chunks) if any("\n" in c for c in chunks) else "\n".join(chunks)).splitlines()


def decode(lines: list[str]) -> bytes:
    """The results file; the last complete block wins, as a retried run prints its own."""
    found: bytes | None = None
    for start, line in enumerate(lines):
        if not (begin := BEGIN.search(line)):
            continue
        body = []
        for line in lines[start + 1 :]:
            if END in line:
                break
            body.append(line.strip())
        else:
            continue
        try:
            data = gzip.decompress(base64.b64decode("".join(body)))
        except (ValueError, OSError, EOFError, zlib.error):  # a missing page can leave a corrupt deflate stream
            data = b""
        if len(data) != int(begin[1]) or hashlib.sha256(data).hexdigest() != begin[2]:
            raise ValueError(
                "the results block does not match its size and sha256: a log page is missing or misordered"
            )
        found = data
    if found is None:
        raise ValueError("no complete QA-EVAL-RESULTS block in the logs")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        args.out.write_bytes(decode(log_lines(args.logs.read_text(encoding="utf-8"))))
    except ValueError as err:
        print(f"decode_results: {err}", file=sys.stderr)
        return 1
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
