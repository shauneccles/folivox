"""Container side of a wave-1 timing pair: bench_native.py twice in a row, one pass of the drama3 subset each, at the
shipped settings (31 CPU-expert layers, 12 threads, Whisper int8_float16 loaded, the image's 200-character tag-aware
chunks), the second variant after the first. Run by w1_pairs.py inside the gate, the locks and timeout -k 10 540.

Usage: w1_pair.py LABEL_A[:opt=v,...] LABEL_B[:opt=v,...]
"""
import subprocess
import sys

BASE = ["/opt/folivox/bin/python", "-u", "/perf/bench/bench_native.py", "--engine", "fish-drama3", "--subset", "drama3",
        "--whisper", "int8_float16", "--opt", "fish_drama3.cpu_expert_layers=31", "--threads", "12",
        "--server", "/opt/audiocpp/bin/audiocpp_server", "--repeats", "1", "--vram-interval", "0.5"]
rc = 0
for spec in sys.argv[1:]:
    label, _, rest = spec.partition(":")
    opts = [x for kv in rest.split(",") if kv for x in ("--opt", kv)]
    rc |= subprocess.run([*BASE, *opts, "--label", label, "--out", f"/sb/results/{label}"]).returncode
sys.exit(rc)
