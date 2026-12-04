"""Drama 3 expert quants against the studio's Q3_K, fragment by fragment (2026-12-03 requant trial).

    python compare.py RUNS [BASE] > compare.json

RUNS holds <model>/<voice>/rows.jsonl from trial_d3q.py; BASE is the baseline model (default d3-q3k), and every other
model folder is paired with it per voice over the fragments both have: QA first-take pass rate, mean and worst WER and
CER, the paired WER difference (mean, fragments worse by more than 0.05), fragments that fail where the base passes,
words lost or added at the ends, takes cut at Drama 3's one-generation budget (1,400 frames), repeats, and speed (RTF,
ms per frame at 44,100/2,048 frames a second; context only on a rented card).
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

FPS = 44100 / 2048
BUDGET_FRAMES = 1400  # Folivox DRAMA3_MAX_TOKENS: one generation per fragment on the windowed server


def rows(p: Path) -> dict:
    if not p.exists():
        return {}
    return {r["id"]: r for r in (json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip())}


def at_budget(r: dict) -> bool:
    return round(r["audio_raw_s"] * FPS) >= BUDGET_FRAMES - 1


def summary(rs: list) -> dict:
    return {
        "fragments": len(rs),
        "qa_pass": sum(bool(r["pass"]) for r in rs),
        "wer_mean": round(statistics.mean(r["wer"] for r in rs), 4) if rs else None,
        "wer_max": max((r["wer"] for r in rs), default=None),
        "cer_mean": round(statistics.mean(r["cer"] for r in rs), 4) if rs else None,
        "lost_end": sum(r["lost_end"] for r in rs), "added_end": sum(r["added_end"] for r in rs),
        "at_budget": [r["id"] for r in rs if at_budget(r)],
        "repeats": [r["id"] for r in rs if r.get("repeats")],
        "fails": [r["id"] for r in rs if not r["pass"]],
        "rtf": round(sum(r["wall_s"] for r in rs) / max(1e-9, sum(r["audio_raw_s"] for r in rs)), 4),
        "ms_per_frame": round(1000 * sum(r["wall_s"] for r in rs)
                              / max(1e-9, FPS * sum(r["audio_raw_s"] for r in rs)), 2),
    }


def main(root: Path, base_model: str) -> dict:
    out: dict = {}
    models = sorted(p.name for p in root.iterdir() if p.is_dir() and (p / "").exists() and p.name.startswith("d3-"))
    for voice_dir in sorted((root / base_model).glob("*")):
        v = voice_dir.name
        base = rows(voice_dir / "rows.jsonl")
        out[v] = {base_model: summary(list(base.values()))}
        for m in models:
            if m == base_model:
                continue
            q = rows(root / m / v / "rows.jsonl")
            ids = sorted(set(base) & set(q))
            s = summary([q[i] for i in ids])
            s["paired"] = {
                "fragments": len(ids),
                "base": summary([base[i] for i in ids]),
                "wer_diff_mean": round(statistics.mean(q[i]["wer"] - base[i]["wer"] for i in ids), 4) if ids else None,
                "cer_diff_mean": round(statistics.mean(q[i]["cer"] - base[i]["cer"] for i in ids), 4) if ids else None,
                "worse_by_0.05_wer": [i for i in ids if q[i]["wer"] - base[i]["wer"] > 0.05],
                "fails_where_base_passes": [i for i in ids if base[i]["pass"] and not q[i]["pass"]],
            }
            out[v][m] = s
    return out


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "d3-q3k"), indent=1))
