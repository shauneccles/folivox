"""Summarise s2_quant/am5_turn.sh runs (OUT/<i>-<model>/): speed passage, fragments, NVML peaks and the server's own
buffer sizes from its log.  python3 am5_summary.py OUT > am5-summary.json"""
from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path

FPS = 44100 / 2048


def jl(p: Path) -> list:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def main(root: Path) -> dict:
    out = {}
    for d in sorted(p for p in root.iterdir() if p.is_dir() and re.match(r"\d+-", p.name)):
        turns, rows = jl(d / "turns.jsonl"), jl(d / "rows.jsonl")
        t = turns[-1] if turns else {}
        sp = t.get("speed_runs") or []
        logs = "\n".join(p.read_text(errors="replace") for p in (d / "native").rglob("*.log"))
        bufs = {k: float(v) for k, v in re.findall(r"(fish_audio\.[\w.]*buffer_mb)[=: ]+([0-9.]+)", logs)}
        out[d.name] = {
            "completed": bool(turns),
            "speed_rtf": [round(r["wall_s"] / r["audio_s"], 4) for r in sp],
            "speed_ms_per_frame": [round(1000 * r["wall_s"] / (r["audio_s"] * FPS), 2) for r in sp],
            "fragments": len(rows),
            "frag_rtf": round(sum(r["wall_s"] for r in rows) / sum(r["audio_raw_s"] for r in rows), 4) if rows else None,
            "frag_ms_per_frame": round(1000 * sum(r["wall_s"] for r in rows)
                                       / (FPS * sum(r["audio_raw_s"] for r in rows)), 2) if rows else None,
            "qa_pass": [r["pass"] for r in rows], "wer": [r["wer"] for r in rows],
            "load_s": t.get("load_s"), "gpu_start_mib": t.get("gpu_start_mib"),
            "gpu_after_whisper_mib": t.get("gpu_after_whisper_mib"), "gpu_after_load_mib": t.get("gpu_after_load_mib"),
            "gpu_peaks_mib": t.get("gpu_peaks_mib"), "server_buffers_mb": bufs,
        }
        if sp:
            out[d.name]["speed_rtf_median"] = statistics.median(out[d.name]["speed_rtf"])
    return out


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1])), indent=1))
