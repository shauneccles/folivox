"""Transcribe WAVs with Whisper large-v3-turbo on the CPU (int8) and print each one's last 220 characters.

Usage (in the perf sandbox, off the card): slots.sh -n 4 -- docker exec perf-sandbox /opt/folivox/bin/python \
    /perf/qa/cpu_asr.py /sb/results/q8-codec-l36/wav/j486.wav ...   (q8: checks whether a long fragment's ending was cut)
"""
import glob
import sys

from faster_whisper import WhisperModel

m = WhisperModel(glob.glob("/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/"
                           "snapshots/*")[0], device="cpu", compute_type="int8", cpu_threads=4)
for p in sys.argv[1:]:
    segs, _ = m.transcribe(p, language="en", temperature=0.0)
    print(p.split("/")[-1], "|", " ".join(s.text.strip() for s in segs)[-220:])
