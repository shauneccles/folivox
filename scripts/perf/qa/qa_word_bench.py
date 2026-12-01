"""Word-check bench (qa-word-check, 2026-12-01): transcripts, word timestamps and second passes on the GPU.

Runs inside the qa-word-check sandbox on two take sets: the perf-qa set (/qa, 89 takes) and the word set this branch
renders (/sb/wordset, qa_word_takes.py). For every take, after Folivox's postprocess:

  live     folivox.qa.asr.FasterWhisper.transcribe as this branch has it (temperature 0, no word timestamps)
  wts      the same call with word_timestamps=True: words, their times and probabilities
  prompt   (takes with must-hear words) live + initial_prompt naming the fragment's must-hear words
  window   (each must-hear word) the word's time window from wts, padded, transcribed alone with the word as prompt

live and wts run --repeats times, interleaved, for timing; prompt and window once. Writes <out>/results.json in
qa_bench.py's shape (takes, variants -> passes -> rows) plus "words" (wts) and "windows".

    python /w/scripts/perf/qa/qa_word_bench.py --set /qa --set /sb/wordset --out /sb/runs/b1 [--repeats 2]
"""
from __future__ import annotations

import argparse
import glob
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

WHISPER_GLOB = "/data/cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/snapshots/*"
PAD = 0.35  # seconds around a must-hear word's window


def load(root: Path, prefix: str):
    import soundfile as sf

    from folivox.audio import postprocess

    out = []
    for t in json.loads((root / "manifest.json").read_text(encoding="utf-8"))["takes"]:
        raw, sr = sf.read(str(root / t["wav"]), dtype="float32")
        if raw.ndim > 1:
            raw = raw.mean(axis=1)
        audio = postprocess(raw, sr)
        out.append({**t, "id": prefix + t["id"], "set": str(root), "audio": audio, "sr": sr, "dur": len(audio) / sr})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", action="append", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeats", type=int, default=2)
    a = ap.parse_args()
    from faster_whisper import WhisperModel
    from qa_word_eval import lexicon_of, names_for

    from folivox import gpu
    from folivox.qa import canonical
    from folivox.qa import words as W
    from folivox.qa.asr import FasterWhisper, _resample

    gpu.whisper_device()  # as a render: torch's CUDA libraries loaded first
    takes = []
    for s in a.set:
        takes += load(Path(s), "" if s.rstrip("/").endswith("qa") else "w:")
    names = {}
    for s in a.set:
        group = [t for t in takes if t["set"] == s]
        names[s] = names_for(group)
    model = WhisperModel(sorted(glob.glob(WHISPER_GLOB))[-1], device="cuda", compute_type="float16")
    fws = {}

    def fw(lang):
        if lang not in fws:
            f = FasterWhisper.__new__(FasterWhisper)
            super(FasterWhisper, f).__init__(lang)
            f._fw = model
            fws[lang] = f
        return fws[lang]

    def wts(t):
        segs, _ = model.transcribe(_resample(t["audio"], t["sr"]), language=fw(t["lang"]).language, beam_size=1,
                                   condition_on_previous_text=False, vad_filter=False, temperature=0.0,
                                   word_timestamps=True)
        segs = list(segs)
        words = [(w.word, round(w.start, 3), round(w.end, 3), round(w.probability, 3)) for s in segs for w in s.words]
        return " ".join(s.text.strip() for s in segs).strip(), words

    for t in takes[:3]:  # warm-up
        fw(t["lang"]).transcribe(t["audio"], t["sr"])
        wts(t)
    res = {"takes": [{k: v for k, v in t.items() if k != "audio"} for t in takes],
           "names": names, "variants": {"live": {"passes": []}, "wts": {"passes": []}, "prompt": {"passes": []}},
           "words": {}, "windows": {}}
    for rep in range(a.repeats):
        for name in ("live", "wts"):
            rows, t0 = {}, time.perf_counter()
            for t in takes:
                t1 = time.perf_counter()
                if t["dur"] <= 0.05:
                    hyp, words = "", []
                elif name == "live":
                    hyp, words = fw(t["lang"]).transcribe(t["audio"], t["sr"]), None
                else:
                    hyp, words = wts(t)
                rows[t["id"]] = {"s": round(time.perf_counter() - t1, 4), "hyp": hyp}
                if words is not None:
                    res["words"][t["id"]] = words
            res["variants"][name]["passes"].append({"pass_s": round(time.perf_counter() - t0, 3), "rows": rows})
            print(json.dumps({"variant": name, "rep": rep, "pass_s": res["variants"][name]["passes"][-1]["pass_s"]}),
                  flush=True)
    rows = {}
    for t in takes:
        must = W.must_hear(t["text"], t["lang"], lexicon_of(t.get("lexicon")), names[t["set"]])
        if not must or t["dur"] <= 0.05:
            continue
        forms = []
        for m in must:
            forms += [f for f in m.forms if f not in forms]
        prompt = ", ".join(forms) + "."
        t1 = time.perf_counter()
        hyp = fw(t["lang"]).transcribe(t["audio"], t["sr"], prompt=prompt)
        rows[t["id"]] = {"s": round(time.perf_counter() - t1, 4), "hyp": hyp, "prompt": prompt}
        # windows: align the reference with the timestamped words, cut each must-hear word's span
        words = res["words"].get(t["id"]) or []
        hw = []  # canonical heard tokens with the index of the whisper word they came from
        for k, (w, *_rest) in enumerate(words):
            hw += [(tok, k) for tok in canonical(w, t["lang"]).split()]
        ref = canonical(t["text"], t["lang"]).split()
        runs = W.align(ref, [x[0] for x in hw], t["lang"])
        for m in must:
            n = len(m.tokens)
            for i in range(len(ref) - n + 1):
                if tuple(ref[i:i + n]) != m.tokens:
                    continue
                js = [j1 + (i2c - i1) for op, i1, i2, j1, j2 in runs if op == "equal"
                      for i2c in range(i1, i2) if i <= i2c < i + n]
                hit = [(j1, j2) for op, i1, i2, j1, j2 in runs if op == "diff" and i1 < i + n and i < max(i2, i1 + 1)]
                idx = sorted(set(js) | {j for j1, j2 in hit for j in range(j1, j2)})
                if idx:
                    ks = [hw[j][1] for j in idx if j < len(hw)]
                    start, end = words[min(ks)][1], words[max(ks)][2]
                else:  # nothing heard there: between the neighbours
                    before = [j1 for op, i1, i2, j1, j2 in runs if i2 <= i and j1 > 0]
                    start = words[hw[max(before) - 1][1]][2] if before and hw else 0.0
                    end = start + 1.5
                lo = max(0, int((start - PAD) * t["sr"]))
                hi = min(len(t["audio"]), int((end + PAD) * t["sr"]))
                clip = t["audio"][lo:hi]
                t2 = time.perf_counter()
                txt = fw(t["lang"]).transcribe(clip, t["sr"], prompt=", ".join(m.forms) + ".") if len(clip) else ""
                res["windows"].setdefault(t["id"], []).append(
                    {"tokens": list(m.tokens), "start": start, "end": end, "hyp": txt,
                     "s": round(time.perf_counter() - t2, 4)})
    res["variants"]["prompt"]["passes"].append({"rows": rows})
    for name in ("live", "wts"):
        meds = [statistics.median(p["rows"][t["id"]]["s"] for t in takes if t["dur"] > 0.05)
                for p in res["variants"][name]["passes"]]
        print(json.dumps({"variant": name, "median_take_s": meds}), flush=True)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
