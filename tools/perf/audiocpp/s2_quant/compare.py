"""Fish S2 Q6_K/Q4_K against q8_0, fragment by fragment (plan item 13).

    python compare.py RUNS > compare.json

RUNS holds <model>/<voice>/rows.jsonl from trial_quant.py for fish-s2 (q8_0), fish-s2-q6k and fish-s2-q4k. For each
quantized model and voice, over the fragments both runs have: QA first-take pass rate, mean and worst WER and CER
against the text, the paired difference to q8_0 (mean, and how many fragments are worse by more than 0.05 WER), words
lost or added at the ends, takes cut at the generation budget, repeats, and the speed (request wall time per second of
audio, and per frame at S2's 44,100/2,048 frames a second) as a paired ratio to q8_0.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

FPS = 44100 / 2048  # Fish S2 codec frames per second of audio


def rows(p: Path) -> dict:
    if not p.exists():
        return {}
    return {r["id"]: r for r in (json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip())}


def summary(rs: list) -> dict:
    return {
        "fragments": len(rs),
        "qa_pass": round(sum(r["pass"] for r in rs) / max(1, len(rs)), 4),
        "wer_mean": round(statistics.mean(r["wer"] for r in rs), 4) if rs else None,
        "wer_max": max((r["wer"] for r in rs), default=None),
        "cer_mean": round(statistics.mean(r["cer"] for r in rs), 4) if rs else None,
        "lost_end": sum(r["lost_end"] for r in rs), "added_end": sum(r["added_end"] for r in rs),
        "at_budget": sum(bool(r.get("at_fish_budget")) for r in rs),
        "repeats": sum(bool(r.get("repeats")) for r in rs),
        "rtf": round(sum(r["wall_s"] for r in rs) / max(1e-9, sum(r["audio_raw_s"] for r in rs)), 4),
        "ms_per_frame": round(1000 * sum(r["wall_s"] for r in rs)
                              / max(1e-9, FPS * sum(r["audio_raw_s"] for r in rs)), 2),
    }


def main(root: Path) -> dict:
    out: dict = {}
    for voice_dir in sorted((root / "fish-s2").glob("*")):
        v = voice_dir.name
        base = rows(voice_dir / "rows.jsonl")
        out[v] = {"q8_0": summary(list(base.values()))}
        for m, name in (("fish-s2-q6k", "q6_k"), ("fish-s2-q4k", "q4_k")):
            q = rows(root / m / v / "rows.jsonl")
            ids = sorted(set(base) & set(q))
            pair_b, pair_q = [base[i] for i in ids], [q[i] for i in ids]
            s = summary(pair_q)
            s["paired_with_q8_0"] = {
                "fragments": len(ids),
                "q8_0": summary(pair_b),
                "wer_diff_mean": round(statistics.mean(q[i]["wer"] - base[i]["wer"] for i in ids), 4) if ids else None,
                "cer_diff_mean": round(statistics.mean(q[i]["cer"] - base[i]["cer"] for i in ids), 4) if ids else None,
                "worse_by_0.05_wer": [i for i in ids if q[i]["wer"] - base[i]["wer"] > 0.05],
                "fails_where_q8_0_passes": [i for i in ids if base[i]["pass"] and not q[i]["pass"]],
            }
            out[v][name] = s
    return out


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), indent=1))
