"""Model trials 2026-12-02: one table across every model and baseline from the boxes' summary.json files.

    python3 compare_all.py OUT.json SUMMARY.json[=LABEL] ...

Per model, both voices pooled: first-take QA pass rate (passes / fragments), mean WER and CER per fragment, CAM++
likeness, drift (WER and likeness slope per 10 fragments, first third against last third), chapter and speed-passage
RTF, cold load, fragments cut at a budget, repeats or babble. LABEL names the box the file came from.
"""
import json
import sys
from statistics import mean

out, srcs = sys.argv[1], sys.argv[2:]
models = {}
for s in srcs:
    path, _, label = s.partition("=")
    for key, v in json.load(open(path)).items():
        if not v.get("fragments"):
            continue
        models.setdefault(v["model"], {"box": label, "voices": {}})["voices"][v["voice"]] = v


def r(x, n=4):
    return None if x is None else round(x, n)


table = {}
for m, d in models.items():
    vs = list(d["voices"].values())
    frags = sum(v["fragments"] for v in vs)
    passes = sum(round(v["qa_pass_rate"] * v["fragments"]) for v in vs)
    table[m] = {
        "box": d["box"], "voices": sorted(d["voices"]), "fragments": frags,
        "qa_first_pass": r(passes / frags, 3), "qa_failed": {v["voice"]: v.get("qa_failed", []) for v in vs},
        "wer_mean": r(mean(v["wer_mean"] for v in vs)), "cer_mean": r(mean(v["cer_mean"] for v in vs)),
        "frags_wer_over_10pct": sum(v.get("frags_wer_over_10pct", 0) for v in vs),
        "likeness": r(mean(v["sim_mean"] for v in vs if v.get("sim_mean") is not None), 3),
        "likeness_by_voice": {v["voice"]: v.get("sim_mean") for v in vs},
        "wer_slope_per10": r(mean(v["wer_slope_per10"] for v in vs)),
        "sim_slope_per10": r(mean(v["sim_slope_per10"] for v in vs if v.get("sim_slope_per10") is not None)),
        "wer_first_last_third": [r(mean(v["wer_first_third"] for v in vs)), r(mean(v["wer_last_third"] for v in vs))],
        "chapter_rtf": r(mean(v["chapter_rtf"] for v in vs), 3),
        "speed_rtf": r(mean(v["speed_rtf_median"] for v in vs if v.get("speed_rtf_median") is not None), 3),
        "cold_load_s": [v.get("cold_load_s_first") for v in vs],
        "budget_cut": sum(len(v.get("budget_cut", [])) for v in vs),
        "repeat_or_babble": {v["voice"]: v.get("repeat_or_babble", []) for v in vs},
        "lost_end_words": sum(v.get("lost_end_words", 0) for v in vs),
        "added_end_words": sum(v.get("added_end_words", 0) for v in vs),
        "sample_rate": vs[0].get("sample_rate"),
        "gpu_peak_mib": max((v.get("gpu_peak_mib") or 0) for v in vs),
    }
json.dump(table, open(out, "w"), indent=1)
for m, t in sorted(table.items(), key=lambda kv: -kv[1]["qa_first_pass"]):
    print(f"{m:14} {t['box']:10} pass {t['qa_first_pass']:.3f} wer {t['wer_mean']:.4f} cer {t['cer_mean']:.4f} "
          f"sim {t['likeness']:.3f} rtf {t['chapter_rtf']:.3f} speed {t['speed_rtf']} slope {t['wer_slope_per10']} "
          f"simslope {t['sim_slope_per10']} cut {t['budget_cut']} rep {t['repeat_or_babble']} >10% {t['frags_wer_over_10pct']}")
