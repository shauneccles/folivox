"""Deeper trial 2026-12-03: one summary per model and voice over the whole of A Scandal in Bohemia (inputs-full, 355
fragments), pooling the rows of every box, the earlier run's rows for the fragments both inputs share (f000-f049, same
text, same seeds) and the retakes of that run's failures (_prefix), and f050 run apart (_f050: its text changed).
Measures: QA first-take rate and the rate after up to two retakes (the studio's next seeds); WER (mean of fragments and
pooled over words) and CER; likeness (CAM++, from each box's likeness.json) and drift (first third against last third,
slope per 10 fragments, fragments of 8 words or more); the kind of each first-take failure; where the word errors fall
(wer_breakdown.classify: names, numbers, fragment starts and ends, whole-fragment failures).
    PYTHONPATH=xall/src python deeper_analyze.py --frags inputs-full/fragments.json --old results-box/audiocpp \
        --runs BOX_OUT ... --summary deeper-summary.json --errors deeper-errors.json
"""
import argparse
import collections
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wer_breakdown import classify, names_in, norm  # noqa: E402


def jl(p):
    return [json.loads(x) for x in p.read_text("utf-8").splitlines() if x.strip()] if p.exists() else []


def load(d: Path, keep=lambda r: True):
    rows = [r for r in jl(d / "rows.jsonl") if keep(r)]
    lk = json.loads((d / "likeness.json").read_text()) if (d / "likeness.json").exists() else {}
    for r in rows:
        r.setdefault("sim", lk.get(r["id"]))
        r["src"] = str(d)
    return rows


def slope_per10(ys):
    if len(ys) < 3:
        return None
    n = len(ys)
    mx, my = (n - 1) / 2, statistics.mean(ys)
    return round(sum((i - mx) * (y - my) for i, y in enumerate(ys)) / sum((i - mx) ** 2 for i in range(n)) * 10, 4)


def thirds(ys):
    if len(ys) < 3:
        return None, None
    k = len(ys) // 3
    return round(statistics.mean(ys[:k]), 4), round(statistics.mean(ys[-k:]), 4)


def kind(r):
    """The kind of a failed take."""
    if r.get("at_fish_budget") or any("budget" in w.lower() and "generation_budget" not in w for w in r.get("log_warnings") or []):
        return "budget cut"
    if r.get("repeats") or r.get("hyp_words", 0) > 1.25 * r.get("ref_words", 0) + 2:
        return "loop or repeat"
    if r.get("lost_end", 0) >= 2 or (r.get("lost_end", 0) >= 1 and r.get("ref_words", 9) <= 6):
        return "dropped ending"
    if r.get("wer", 0) > 0.5:
        return "babble or wrong words"
    if r.get("lost_start", 0) >= 2:
        return "dropped start"
    if r.get("added_end", 0) >= 1:
        return "added at the end"
    return "misread words"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frags", required=True)
    ap.add_argument("--old", required=True)
    ap.add_argument("--old-max", type=int, default=50)
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--summary", required=True)
    ap.add_argument("--errors", required=True)
    a = ap.parse_args()
    frags = json.loads(Path(a.frags).read_text("utf-8"))["fragments"]
    by_id = {f["id"]: f for f in frags}
    names = names_in(frags)
    runs = [Path(x) for x in a.runs]
    keys = sorted({(p.parent.parent.name, p.parent.name) for r in runs for p in r.glob("*/*/rows.jsonl")
                   if not p.parent.parent.name.startswith("_")})
    summary, errors, all_rows = {}, {}, {}
    for model, voice in keys:
        rows = {}
        new_ids = set()
        for r in runs:
            for x in load(r / model / voice):
                rows[x["id"]] = x
                new_ids.add(x["id"])
        if not any(i in new_ids for i in ("f000", "f001")):  # a baseline: the earlier run's rows for the shared text
            for x in load(Path(a.old) / model / voice, lambda r: r["index"] < a.old_max):
                rows.setdefault(x["id"], x)
        for r in runs:
            for x in load(r / "_f050" / model / voice):
                rows[x["id"]] = x
        retaken = {}
        for r in runs:
            for x in load(r / "_prefix" / model / voice):
                retaken[x["id"]] = x
        for i, x in retaken.items():
            if i in rows and not rows[i]["pass"]:
                # the earlier run's failed take, then this run's takes (another card: the same seed need not fail again)
                old = {k: rows[i].get(k) for k in ("pass", "wer", "hyp")}
                if x.get("takes"):  # the rerun's same-seed take is dropped: the retakes' seeds (+7919 k) follow the old take
                    rows[i]["takes_rerun"] = [old] + x["takes"][1:]
                else:  # the same seed passed on the other card, so no retake was run
                    rows[i]["same_seed_passed_elsewhere"] = True
        all_rows[(model, voice)] = rows
        rs = sorted((r for r in rows.values() if r["id"] in by_id), key=lambda r: r["index"])
        missing = [f["id"] for f in frags if f["id"] not in rows]
        fails = [r for r in rs if not r["pass"]]
        takes_of = lambda r: r.get("takes") or r.get("takes_rerun")
        fixed2 = [r["id"] for r in fails if takes_of(r) and len(takes_of(r)) >= 2 and takes_of(r)[1]["pass"]]
        fixed3 = [r["id"] for r in fails if takes_of(r) and len(takes_of(r)) >= 3 and takes_of(r)[2]["pass"]]
        never = [r["id"] for r in fails if takes_of(r) and not any(t["pass"] for t in takes_of(r))]
        untried = [r["id"] for r in fails if not takes_of(r)]
        retake_kinds = collections.Counter()
        for r in fails:
            for t in (takes_of(r) or [])[1:]:
                if not t["pass"]:
                    retake_kinds[kind({**r, **t})] += 1
        long = [r for r in rs if r["ref_words"] >= 8]
        lsims = [r["sim"] for r in long if r.get("sim") is not None]
        words = sum(r["ref_words"] for r in rs)
        wf, wl = thirds([r["wer"] for r in long])
        sf_, sl = thirds(lsims)
        cls, ex, whole = collections.Counter(), collections.defaultdict(list), []
        for r in rs:
            f = by_id[r["id"]]
            try:
                from folivox.qa import strip_hallucinations
                h = strip_hallucinations(r.get("hyp") or "", f["source"], "en")
            except ImportError:
                h = r.get("hyp") or ""
            errs = classify(norm(f["source"]), norm(h), names)
            if r["wer"] > 0.5:
                cls["whole fragment"] += len(errs)
                whole.append({"id": r["id"], "wer": r["wer"], "source": f["source"], "hyp": r.get("hyp")})
                continue
            for e in errs:
                cls[e["cls"]] += 1
                ex[e["cls"]].append(f'{r["id"]}: {e["ref"]!r} -> {e["hyp"]!r}')
        k = f"{model}:{voice}"
        summary[k] = {
            "model": model, "voice": voice, "fragments": len(rs), "missing": missing[:20], "missing_n": len(missing),
            "words": words,
            "qa_first_take": round(1 - len(fails) / len(rs), 4),
            "qa_failed": [r["id"] for r in fails],
            "qa_after_retakes": round(1 - (len(never) + len(untried)) / len(rs), 4),
            "retakes": {"failed_first": len(fails), "fixed_by_take2": fixed2, "fixed_by_take3": fixed3,
                        "never_passed": never, "not_retaken": untried,
                        "same_seed_passed_on_another_card": [r["id"] for r in fails if r.get("same_seed_passed_elsewhere")], "retake_fail_kinds": dict(retake_kinds)},
            "failure_kinds": dict(collections.Counter(kind(r) for r in fails)),
            "failures": [{"id": r["id"], "kind": kind(r), "wer": r["wer"], "source": by_id[r["id"]]["source"][:120],
                          "hyp": (r.get("hyp") or "")[:160], "takes": [(t["pass"], t["wer"], (t.get("hyp") or "")[:80])
                                                                         for t in (takes_of(r) or [])[1:]]} for r in fails],
            "wer_mean": round(statistics.mean(r["wer"] for r in rs), 4),
            "wer_pooled": round(sum(r["wer"] * r["ref_words"] for r in rs) / words, 4),
            "cer_mean": round(statistics.mean(r["cer"] for r in rs), 4),
            "frags_wer_over_10pct": sum(r["wer"] > 0.10 for r in rs),
            "lost_end_frags": sum(r["lost_end"] > 0 for r in rs), "added_end_frags": sum(r["added_end"] > 0 for r in rs),
            "repeat_frags": [r["id"] for r in rs if r.get("repeats")],
            "budget_cut": [r["id"] for r in rs if kind(r) == "budget cut"],
            "wer_first_third": wf, "wer_last_third": wl, "wer_slope_per10": slope_per10([r["wer"] for r in long]),
            "sim_mean": round(statistics.mean(lsims), 4) if lsims else None, "sim_min": round(min(lsims), 4) if lsims else None,
            "sim_n": len(lsims), "sim_first_third": sf_, "sim_last_third": sl, "sim_slope_per10": slope_per10(lsims),
            "sim_low_frags": [r["id"] for r in long if r.get("sim") is not None and r["sim"] < (statistics.mean(lsims) - 0.08)] if lsims else [],
            "audio_s": round(sum(r["audio_s"] for r in rs), 1),
            "chapter_rtf": round(sum(r["wall_s"] for r in rs if "wall_s" in r) / sum(r["audio_raw_s"] for r in rs), 3),
            "sample_rate": rs[0]["sr"],
            "word_errors": dict(cls), "word_error_rate_by_class": {c: round(n / words, 5) for c, n in cls.items()},
        }
        errors[k] = {"whole_fragment_failures": whole, "examples": ex}
        s = summary[k]
        print(k, s["fragments"], "miss", s["missing_n"], "QA1", s["qa_first_take"], "QA3", s["qa_after_retakes"],
              "WERm", s["wer_mean"], "WERp", s["wer_pooled"], "sim", s["sim_mean"], s["sim_first_third"], s["sim_last_third"],
              s["failure_kinds"], s["word_errors"])
    # fragments that fail for most models: the QA's limit on that text (a homophone Whisper prefers, a name, a short
    # line), not one model's reading. A model's own failures are the rest.
    fail_by = collections.defaultdict(set)
    models = sorted({m for m, _ in keys})
    for (m, v), rows in all_rows.items():
        for r in rows.values():
            if not r["pass"]:
                fail_by[r["id"]].add(m)
    hard = sorted(i for i, ms in fail_by.items() if len(ms) >= max(3, (len(models) + 1) // 2))
    for k, s in summary.items():
        own = [i for i in s["qa_failed"] if i not in hard]
        s["hard_fragments"] = len(hard)
        s["own_failures"] = own
        s["qa_first_take_own"] = round(1 - len(own) / s["fragments"], 4)
    summary["_hard_fragments"] = {i: sorted(fail_by[i]) for i in hard}
    Path(a.summary).write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", "utf-8")
    Path(a.errors).write_text(json.dumps(errors, indent=1, ensure_ascii=False) + "\n", "utf-8")


if __name__ == "__main__":
    main()
