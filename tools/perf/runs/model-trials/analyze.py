"""Model trials 2026-12-02 (in audio.cpp): summarise the runs, CPU only (no GPU, no locks).

    python analyze.py --runs /out --inputs /inputs --samples /samples --summary /out/summary.json [--pairs m:v ...]

Per model and voice (runs/<model>/<voice>/rows.jsonl, turns.jsonl, and runs/win.jsonl):
- accuracy: first-take QA pass rate at the studio's standard level, WER and CER per fragment, words lost or added at
  the start and end of fragments;
- long form: WER and likeness over the chapter (first third against last third, least-squares slope per 10
  fragments), takes cut at a generation budget, repeats or babble;
- likeness: CAM++ (campplus.onnx from the studio's CosyVoice 3 folder, folivox.voices.likeness.Embedder) between the
  voice's reference clip and each fragment;
- speed: warm RTF of the 300-character passage and over the chapter (server request time / audio), cold load;
- memory: NVML device memory at the start, the peak and the end of each turn, and Windows' shared GPU memory growth;
- samples: the chapter joined with Folivox's pauses; its first 60 s and last 60 s as m4a in --samples/<model>/.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

CAMPP = Path(os.environ.get("TRIAL_MW", "/mw")) / "campplus/campplus.onnx"  # FunAudioLLM/Fun-CosyVoice3-0.5B-2512 @ 29e01c4e
VOICES = Path(__import__("folivox.voices", fromlist=["x"]).__file__).parent


def jl(p: Path) -> list:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def slope_per10(ys: list[float]) -> float | None:
    if len(ys) < 3:
        return None
    x = np.arange(len(ys), dtype=float)
    return round(float(np.polyfit(x, np.asarray(ys, float), 1)[0]) * 10, 4)


def thirds(ys: list[float]) -> tuple[float | None, float | None]:
    if len(ys) < 3:
        return None, None
    k = len(ys) // 3
    return round(statistics.mean(ys[:k]), 4), round(statistics.mean(ys[-k:]), 4)


def chapter_audio(d: Path, rows: list, frags: dict) -> tuple[np.ndarray, int]:
    parts, sr = [], None
    for r in sorted(rows, key=lambda r: r["index"]):
        a, s = sf.read(str(d / "wav" / f"{r['id']}.wav"), dtype="float32")
        sr = sr or s
        if s != sr:
            raise ValueError("mixed sample rates")
        parts += [a, np.zeros(int(sr * frags[r["id"]]["pause_after"]), np.float32)]
    return np.concatenate(parts), sr


def m4a(src: Path, dst: Path, start: float | None, dur: float, from_end: bool = False):
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    cmd += ["-sseof", f"-{dur}"] if from_end else ["-ss", str(start or 0)]
    cmd += ["-i", str(src), "-t", str(dur), "-ac", "1", "-c:a", "aac", "-b:a", "48k", str(dst)]
    subprocess.run(cmd, check=True)


def summarise(d: Path, model: str, voice: str, frags: dict, speed_src: str, emb, win: list, samples: Path | None) -> dict:
    rows = sorted(jl(d / "rows.jsonl"), key=lambda r: r["index"])
    turns = jl(d / "turns.jsonl")
    out: dict = {"model": model, "voice": voice, "fragments": len(rows), "of": len(frags)}
    if not rows:
        return out
    # likeness
    sims = []
    if emb is not None:
        ref, rsr = sf.read(str(VOICES / f"{voice}.flac"), dtype="float32")
        if ref.ndim > 1:
            ref = ref.mean(axis=1)
        e_ref = emb.embed(ref, rsr)
        for r in rows:
            a, s = sf.read(str(d / "wav" / f"{r['id']}.wav"), dtype="float32")
            r["sim"] = round(float(np.dot(e_ref, emb.embed(a, s))), 4) if len(a) > s * 0.3 else None
            sims.append(r["sim"])
        (d / "likeness.json").write_text(json.dumps({r["id"]: r["sim"] for r in rows}, indent=0) + "\n")
    elif (d / "likeness.json").exists():  # summarised again away from the box: the likeness it measured there
        saved = json.loads((d / "likeness.json").read_text())
        for r in rows:
            r["sim"] = saved.get(r["id"])
    wers = [r["wer"] for r in rows]
    long = [r for r in rows if r["ref_words"] >= 8]  # likeness and drift on fragments of a sentence or more
    lsims = [r["sim"] for r in long if r.get("sim") is not None]
    sec_per_char = statistics.median(r["audio_s"] / max(1, r["chars"]) for r in long)
    babble = [r["id"] for r in rows if r["repeats"] or r["hyp_words"] > 1.25 * r["ref_words"] + 2
              or (r["chars"] >= 40 and r["audio_s"] / r["chars"] > 1.8 * sec_per_char)]
    cut = [r["id"] for r in rows if r.get("at_fish_budget") or any("budget" in w.lower() and "generation_budget" not in w for w in r.get("log_warnings", []))]  # drama3 traces its budget on every request
    wf, wl = thirds([r["wer"] for r in long])
    sf_, sl = thirds(lsims)
    out.update({
        "qa_pass_rate": round(sum(r["pass"] for r in rows) / len(rows), 3),
        "qa_failed": [r["id"] for r in rows if not r["pass"]],
        "wer_mean": round(statistics.mean(wers), 4), "wer_median": round(statistics.median(wers), 4),
        "wer_pooled": round(sum(r["wer"] * r["ref_words"] for r in rows) / sum(r["ref_words"] for r in rows), 4),
        "cer_mean": round(statistics.mean(r["cer"] for r in rows), 4),
        "frags_wer_over_10pct": sum(r["wer"] > 0.10 for r in rows),
        "lost_end_frags": sum(r["lost_end"] > 0 for r in rows), "lost_end_words": sum(r["lost_end"] for r in rows),
        "lost_start_words": sum(r["lost_start"] for r in rows),
        "added_end_frags": sum(r["added_end"] > 0 for r in rows), "added_end_words": sum(r["added_end"] for r in rows),
        "added_start_words": sum(r["added_start"] for r in rows),
        "lost_end_examples": [(r["id"], r["lost_end_words"]) for r in rows if r["lost_end"] > 0][:6],
        "added_end_examples": [(r["id"], r["added_end_words"]) for r in rows if r["added_end"] > 0][:6],
        "wer_first_third": wf, "wer_last_third": wl, "wer_slope_per10": slope_per10([r["wer"] for r in long]),
        "budget_cut": cut, "repeat_or_babble": babble,
        "sim_mean": round(statistics.mean(lsims), 4) if lsims else None,
        "sim_min": round(min(lsims), 4) if lsims else None,
        "sim_first_third": sf_, "sim_last_third": sl, "sim_slope_per10": slope_per10(lsims),
        "audio_s": round(sum(r["audio_s"] for r in rows), 1),
        "chapter_rtf": round(sum(r["wall_s"] for r in rows) / sum(r["audio_raw_s"] for r in rows), 3),
        "qa_rtf": round(sum(r["qa_s"] for r in rows) / sum(r["audio_s"] for r in rows), 4),
        "sample_rate": rows[0]["sr"],
    })
    sp = [x for t in turns for x in t.get("speed_runs", [])]
    out["speed_rtf_median"] = round(statistics.median(x["wall_s"] / x["audio_s"] for x in sp), 3) if sp else None
    out["speed_runs"] = sp
    out["load_s"] = [t.get("load_s") for t in turns]
    out["cold_load_s_first"] = turns[0].get("load_s") if turns else None
    out["warmup_s"] = [t.get("warmup_s") for t in turns]
    peaks = [max(v for k, v in t["gpu_peaks_mib"].items() if k in ("warmup", "speed", "requests", "server_load"))
             for t in turns if t.get("gpu_peaks_mib")]
    out["gpu"] = [{"start": t.get("gpu_start_mib"), "after_whisper": t.get("gpu_after_whisper_mib"),
                   "after_load": t.get("gpu_after_load_mib"), "peak": p, "end": t.get("gpu_end_mib"),
                   "engine_delta_peak": p - t.get("gpu_after_whisper_mib", 0)}
                  for t, p in zip([t for t in turns if t.get("gpu_peaks_mib")], peaks)]
    out["gpu_peak_mib"] = max(peaks) if peaks else None
    out["engine_plus_whisper_peak_mib"] = (max(p - t["gpu_start_mib"] for t, p in zip(
        [t for t in turns if t.get("gpu_peaks_mib")], peaks)) if peaks else None)
    mine = [w for w in win if w["label"].startswith(f"{model}/{voice}/") and isinstance(w.get("win"), dict)]
    out["win_shared_growth_mb"] = max((w["win"].get("shared_growth_mb") or 0) for w in mine) if mine else None
    out["win_dedicated_peak_mb"] = max((w["win"].get("dedicated_peak_mb") or 0) for w in mine) if mine else None
    out["turns"] = len(turns)
    if samples is not None and len(rows) == len(frags):
        audio, sr = chapter_audio(d, rows, frags)
        wav = d / "chapter.wav"
        sf.write(str(wav), audio, sr, subtype="PCM_16")
        out["chapter_s"] = round(len(audio) / sr, 1)
        a = samples / model / f"{voice}-first-60s.m4a"
        b = samples / model / f"{voice}-last-60s.m4a"
        m4a(wav, a, 0, 60)
        m4a(wav, b, None, 60, from_end=True)
        out["samples"] = [str(a), str(b)]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="/out")
    ap.add_argument("--inputs", default="/inputs")
    ap.add_argument("--samples")
    ap.add_argument("--summary", required=True)
    ap.add_argument("--pairs", nargs="*")
    a = ap.parse_args()
    runs = Path(a.runs)
    data = json.loads((Path(a.inputs) / "fragments.json").read_text(encoding="utf-8"))
    frags = {f["id"]: f for f in data["fragments"]}
    from folivox.voices.likeness import Embedder
    emb = Embedder(CAMPP) if CAMPP.is_file() else None
    win = jl(runs / "win.jsonl")
    pairs = a.pairs or [f"{m.name}:{v.name}" for m in sorted(runs.iterdir()) if m.is_dir() and m.name not in
                        ("home", "cache", "config", "tmp", "_prefix", "samples") for v in sorted(m.iterdir()) if (v / "rows.jsonl").exists()]
    summary = json.loads(Path(a.summary).read_text()) if Path(a.summary).exists() else {}
    for p in pairs:
        model, voice = p.split(":")
        s = summarise(runs / model / voice, model, voice, frags, data["speed"]["text"], emb, win,
                      Path(a.samples) if a.samples else None)
        summary[p] = s
        print(json.dumps({k: s.get(k) for k in ("model", "voice", "fragments", "qa_pass_rate", "wer_mean", "cer_mean",
                                                "sim_mean", "chapter_rtf", "speed_rtf_median", "gpu_peak_mib",
                                                "win_shared_growth_mb", "budget_cut", "repeat_or_babble")}), flush=True)
    Path(a.summary).write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
