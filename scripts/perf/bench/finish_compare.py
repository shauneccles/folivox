"""The chapter finishing step, old against new (ship batch, 2026-12-01): ffmpeg loudnorm against Folivox's build_chapter.

Usage: uv run python scripts/perf/bench/finish_compare.py [--repeat N] TAKE.wav|flac ...   (run inside a Folivox checkout's env)

Joins the takes (0.6 s pauses, 0.3 s lead-in, repeated N times) as build_chapter does, then writes the chapter twice: with
the old path (ffmpeg loudnorm=I=-18:TP=-1.5:LRA=11, dynamic) and with the current assemble.build_chapter (numpy BS.1770
measure, one volume+alimiter pass, true-peak guard). Prints each one's time and ffmpeg ebur128 integrated loudness, LRA and
true peak. On the bundled en-*.flac voices: old -18.1 / -1.5 dBTP, new -18.0 / -1.7; on 20 min of CosyVoice takes old
10.8 s, new 4.9 s at -18.2 / -18.1 LUFS.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from folivox.audio import load
from folivox.audio.assemble import build_chapter


def ebu(path: Path) -> tuple[float, float, float]:
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    tail = err[err.rfind("Summary:"):]
    g = lambda k: float(re.search(rf"{k}:\s+(-?[\d.]+|-inf)", tail).group(1))  # noqa: E731
    return g("I"), g("LRA"), g("Peak")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("takes", nargs="+", type=Path)
    ap.add_argument("--repeat", type=int, default=1)
    a = ap.parse_args()
    sr = load(a.takes[0])[1]
    parts = [(p, 0.6) for p in a.takes if load(p)[1] == sr] * a.repeat
    d = Path(tempfile.mkdtemp())
    t0 = time.time()
    build_chapter(parts, d / "new.flac", sr)
    t_new = time.time() - t0
    pieces = [np.zeros(int(sr * 0.3), np.float32)]
    for p, pause in parts:
        pieces += [load(p)[0], np.zeros(int(sr * pause), np.float32)]
    raw = d / "raw.wav"
    sf.write(str(raw), np.concatenate(pieces), sr, subtype="PCM_16")
    t0 = time.time()
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw), "-af", "loudnorm=I=-18:TP=-1.5:LRA=11",
                    "-ar", str(sr), "-ac", "1", "-c:a", "flac", str(d / "old.flac")], check=True)
    t_old = time.time() - t0
    print(f"{len(parts)} takes, {len(np.concatenate(pieces)) / sr:.0f} s at {sr} Hz; (I LUFS, LRA LU, true peak dBTP)")
    print("raw          ", ebu(raw))
    print(f"old {t_old:5.1f} s ", ebu(d / "old.flac"))
    print(f"new {t_new:5.1f} s ", ebu(d / "new.flac"))


if __name__ == "__main__":
    main()
