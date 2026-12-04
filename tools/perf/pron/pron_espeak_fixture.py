"""Record espeak-ng's readings of the spike's public-domain names and the hint words (folivox.text.readings.COMMON)
for tests/fixtures/espeak_en.json, so the tests run without espeak-ng. Run where espeak-ng is installed (the sandbox):

    python /w/tools/perf/pron/pron_espeak_fixture.py --out /sb/espeak_en.json

The output is espeak-ng's ``--ipa --sep=" "`` text for each word, as folivox.text.readings.espeak_reading reads it.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    from folivox.text.readings import COMMON

    names = [n["word"] for f in ("pron_tune_targets.json", "pron_stress_targets.json")
             for n in json.loads((HERE / f).read_text("utf-8"))["names"]]
    words = sorted(set(names) | set(COMMON))
    version = subprocess.run(["espeak-ng", "--version"], capture_output=True, text=True).stdout.strip()
    out = {"espeak": version, "voice": "en-us", "words": {}}
    for w in words:
        r = subprocess.run(["espeak-ng", "-q", "-v", "en-us", "--ipa", "--sep= "], input=w, capture_output=True,
                           text=True, encoding="utf-8", check=True)
        out["words"][w] = r.stdout.strip()
    Path(a.out).write_text(json.dumps(out, indent=1, ensure_ascii=False, sort_keys=True) + "\n", "utf-8")
    print(len(words), "words")


if __name__ == "__main__":
    main()
