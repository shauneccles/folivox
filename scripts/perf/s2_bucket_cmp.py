"""Medians per build over s2_bucket_check.py run outputs.

Slow-step ms per step and wall/RTF per request, by text (S, L), and the single end-of-run NVML read (whole card,
MiB). Usage: s2_bucket_cmp.py RESULTS_DIR, which holds turn dirs u1, u2, ...
"""
import glob
import json
import statistics
import sys


def main(root: str) -> dict:
    rows: dict = {}
    for f in sorted(glob.glob(root + "/u[0-9]*/*/*/result.json")):
        with open(f) as fh:
            res = json.load(fh)
        if res.get("mode") == "streaming":
            continue
        turn, variant, _order = f.split("/")[-4:-1]
        d = rows.setdefault(variant, {"S_step": [], "L_step": [], "S_wall": [], "L_wall": [], "S_rtf": [],
                                      "L_rtf": [], "gpu_end": [], "turns": set()})
        d["turns"].add(turn)
        d["gpu_end"].append(res["gpu_mib"].get("end"))
        for r in res["rows"]:
            t = r["text"]
            calls = r.get("calls") or []
            runs = sum(c["step_runs"] for c in calls)
            if runs:
                d[t + "_step"].append(sum(c["step_graph_ms"] for c in calls) / runs)
            d[t + "_wall"].append(r["wall_s"])
            d[t + "_rtf"].append(r["wall_s"] / r["audio_s"])
    out = {}
    for k, d in rows.items():
        out[k] = {m: round(statistics.median(v), 3) for m, v in d.items() if m != "turns" and v and None not in v}
        out[k]["n_S"] = len(d["S_wall"])
        out[k]["turns"] = sorted(d["turns"])
    return out


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1]), indent=1))
