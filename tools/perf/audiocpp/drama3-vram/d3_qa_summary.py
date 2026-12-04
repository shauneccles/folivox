#!/usr/bin/env python3
"""Summarise d3_qa.py results (2026-12-04): per config, the layer count the sizing landed on, the card's state, the
chapter's wall time, synthesis and QA seconds, RTF per fragment and the server's backbone step per frame.

Usage: d3_qa_summary.py RESULTS_DIR...   (each holds NAME/result.json)
"""
import json
import sys
from pathlib import Path


def main():
    rows = []
    for d in sys.argv[1:]:
        for p in sorted(Path(d).glob("*/result.json")):
            r = json.loads(p.read_text())
            takes = r.get("takes", [])
            reqs = [q for q in r.get("server_requests", []) if q.get("drama3.generated_frames", 0) > 20]
            frames = sum(q["drama3.generated_frames"] for q in reqs)
            step = sum(q.get("drama3.backbone_step_ms", 0) for q in reqs)
            tower = sum(q.get("drama3.tower_ms", 0) for q in reqs)
            audio = sum(t["duration_s"] for t in takes)
            tts = sum(t["tts_s"] or 0 for t in takes)
            qa = sum(t["qa_s"] or 0 for t in takes)
            stages = (r.get("runs") or [{}])[-1].get("timings", {})
            rows.append({"run": f"{Path(d).name}/{r['config']}", "mode": r["mode"], "rc": r["rc"],
                         "layers": r.get("cpu_expert_layers"), "free_before_mib": r.get("free_before_mib"),
                         "peak_used_mib": r.get("peak_used_mib"), "wall_s": r["wall_s"], "fragments": len(takes),
                         "attempts": sum(t["attempts"] for t in takes), "audio_s": round(audio, 1),
                         "tts_s": round(tts, 1), "qa_s": round(qa, 1), "rtf_tts": round(tts / audio, 3) if audio else None,
                         "rtf_wall": round(r["wall_s"] / audio, 3) if audio else None,
                         "step_ms_frame": round(step / frames, 2) if frames else None,
                         "tower_ms_frame": round(tower / frames, 2) if frames else None, "frames": frames,
                         "frag_rtf": [round((t["tts_s"] or 0) / t["duration_s"], 2) for t in takes],
                         "qa_per_take": [round(t["qa_s"] or 0, 2) for t in takes],
                         "stages": {k: (round(v, 1) if isinstance(v, (int, float)) else v) for k, v in stages.items()
                                    if not isinstance(v, (dict, list))}})
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main()
