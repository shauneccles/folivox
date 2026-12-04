"""Summary of a full_suite.sh run (perf hunt, 2026-12-02): OUT/summary.json and OUT/summary.txt.

Per variant: each pair's pass time (median of the passes of s2_bench.py's 6-fragment set) against main's in the same pair, the
median of those ratios as a change in %, the order of each pair, and the identity verdicts of the variant's takes against main's
(s2_token_check.py in the pair logs). Also whether main's takes are the same in every pair (the run-to-run baseline).
"""
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

out = Path(sys.argv[1])
pairs = out / "pairs"
LABEL = re.compile(r"^(f|r|x\d+)-(.+?)(-ref)?$")


def wavs(d: Path) -> dict:
    return {p.stem: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((d / "wav").glob("*.wav"))}


runs = {}
for res in sorted(pairs.glob("*/result.json")):
    m = LABEL.match(res.parent.name)
    if not m:
        continue
    r = json.loads(res.read_text())
    runs[res.parent.name] = {"kind": m[1], "variant": m[2], "ref": bool(m[3]), "pass_wall_s": r["summary"]["pass_wall_s"]["median"],
                             "rtf": r["summary"]["rtf"]["median"], "load_s": r.get("load_s"), "wavs": wavs(res.parent),
                             "vram_peak_mib": r.get("vram_peak_mib"), "gpu": r.get("gpu")}
verdicts = {}
for log in sorted(pairs.glob("pair-*.log")):
    text = log.read_text(errors="replace")
    m = re.search(r"-> (IDENTICAL|DIFFERENT)", text)
    verdicts[log.stem.removeprefix("pair-")] = (m[1] if m else "NO VERDICT", next((ln for ln in text.splitlines() if "->" in ln), ""))

ref_wavs = [r["wavs"] for r in runs.values() if r["ref"]]
baseline_same = all(w == ref_wavs[0] for w in ref_wavs) if ref_wavs else None
by_variant = {}
for name, r in runs.items():
    if r["ref"]:
        continue
    base = runs.get(name + "-ref")
    if not base:
        continue
    first = "main" if (r["kind"] == "f" or (r["kind"].startswith("x") and int(r["kind"][1:]) % 2 == 1)) else r["variant"]
    log_key = name if first == "main" else name + "-ref"  # s2_pair.sh names the log after the pair's second label
    v = by_variant.setdefault(r["variant"], {"pairs": []})
    v["pairs"].append({"pair": name, "first": first, "variant_s": r["pass_wall_s"], "main_s": base["pass_wall_s"],
                       "ratio": round(r["pass_wall_s"] / base["pass_wall_s"], 4),
                       "identity": verdicts.get(log_key, ("NO VERDICT", ""))[0],
                       "same_wavs_as_main": r["wavs"] == base["wavs"]})
for v in by_variant.values():
    ratios = [p["ratio"] for p in v["pairs"]]
    v["median_change_pct"] = round((statistics.median(ratios) - 1) * 100, 1)
    v["range_pct"] = [round((min(ratios) - 1) * 100, 1), round((max(ratios) - 1) * 100, 1)]
    v["identical_in_every_pair"] = all(p["same_wavs_as_main"] for p in v["pairs"])
summary = {"gpu": next((r["gpu"] for r in runs.values() if r.get("gpu")), None), "main_takes_same_in_every_pair": baseline_same,
           "main_pass_wall_s": [r["pass_wall_s"] for r in runs.values() if r["ref"]], "variants": by_variant, "runs": {
               k: {x: y for x, y in r.items() if x != "wavs"} for k, r in runs.items()}}
(out / "summary.json").write_text(json.dumps(summary, indent=1))
lines = [f"gpu: {summary['gpu']}", f"main's takes identical in every pair: {baseline_same}",
         "variant | pairs | median change vs main | range | WAV-identical to main"]
for name, v in by_variant.items():
    lines.append(f"{name} | {len(v['pairs'])} ({', '.join(p['first'] + ' first' for p in v['pairs'])}) | {v['median_change_pct']:+.1f} % | "
                 f"{v['range_pct'][0]:+.1f} .. {v['range_pct'][1]:+.1f} % | {v['identical_in_every_pair']}")
(out / "summary.txt").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
