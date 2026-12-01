"""Second-stage pronunciation check of listed words with a phoneme recogniser (qa-asr-bench, 2026-12-01).

A "Words to check" entry says how a word should sound ("Persephone = Per-seff-oh-nee"); quality control compares the
take with the respelled text. Here a phoneme recogniser (wav2vec2 CTC over espeak phones) listens to the take, and the
phones it hears where the word should be are compared with espeak-ng's phones for the respelling.

For each case: the reference text is split at the respelling into prefix, word and suffix; each is phonemised with
espeak-ng (phonemizer, no stress marks) and joined. Two scores for the word's span:
  per   phone error rate: the greedy CTC transcript aligned (Levenshtein) to the expected phones, edits inside the
        word's span over its length; per_soft charges a quarter for a substitution between allophones (length
        marks, reduced vowels with each other, a US flap for t/d);
  gop   goodness of pronunciation: a Viterbi CTC alignment of the expected phones gives the word's frames; the mean
        over them of log P(expected phone) - log P(best phone). 0 = the model hears exactly what was expected;
        gop_rel subtracts the same mean over the rest of the sentence (how well the take as a whole matches).
Cases: the held-out set's name takes (a respelling read right, and a wrong respelling read instead), and the eval
set's four mispronounced-name takes against the same fragments read right.

    python phoneme_check.py --model /sb/hf/wav2vec2-lv-60-espeak-cv-ft --sets /sb/sets/eval,/sb/sets/heldout \
        --out /sb/qa/phon-lv60.json
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ESPEAK_LANG = {"en": "en-us", "fr": "fr-fr", "ru": "ru", "de": "de", "es": "es"}
# eval set (qa_evalset.json): the mispronounced-name takes, the fragment they come from, the word and the misreading
EVAL_NAMES = {"name-f02": ("f02", "Tortoise"), "name-f08": ("f08", "Grasshopper"), "name-f06": ("f06", "North"),
              "name-t04": ("t04", "Tortoise")}


def espeak_setup():
    import espeakng_loader
    from phonemizer.backend.espeak.wrapper import EspeakWrapper

    os.environ["ESPEAK_DATA_PATH"] = espeakng_loader.get_data_path()
    EspeakWrapper.set_library(espeakng_loader.get_library_path())
    if hasattr(EspeakWrapper, "set_data_path"):
        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())


def phones(text: str, lang: str) -> list[str]:
    from phonemizer import phonemize
    from phonemizer.separator import Separator

    if not text.strip():
        return []
    out = phonemize(text, language=ESPEAK_LANG.get(lang, lang), backend="espeak",
                    separator=Separator(phone=" ", word="|", syllable=""), strip=True, with_stress=False,
                    preserve_punctuation=False, njobs=1)
    return out.replace("|", " ").split()


REDUCED = {"ə", "ɪ", "ᵻ", "ɐ", "ʊ", "ɨ", "i", "ɚ"}
FLAPS = {"ɾ", "t", "d"}


def hard(a: str, b: str) -> float:
    return float(a != b)


def soft(a: str, b: str) -> float:
    """A substitution between allophones costs little: length marks, reduced vowels with each other, a US flap."""
    a2, b2 = a.replace("ː", ""), b.replace("ː", "")
    if a2 == b2:
        return 0.0
    if a2 in REDUCED and b2 in REDUCED:
        return 0.25
    if a2 in FLAPS and b2 in FLAPS:
        return 0.25
    return 1.0


def align(ref: list[str], hyp: list[str], cost=hard):
    """Levenshtein with backtrace: for each ref index, the hyp tokens aligned to it (sub/match) or inserted before."""
    n, m = len(ref), len(hyp)
    d = np.zeros((n + 1, m + 1))
    d[:, 0] = np.arange(n + 1)
    d[0, :] = np.arange(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + cost(ref[i - 1], hyp[j - 1]))
    ops = []  # (ref index or None, hyp index or None)
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and np.isclose(d[i, j], d[i - 1, j - 1] + cost(ref[i - 1], hyp[j - 1])):
            ops.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif i > 0 and np.isclose(d[i, j], d[i - 1, j] + 1):
            ops.append((i - 1, None))
            i -= 1
        else:
            ops.append((None, j - 1))
            j -= 1
    return ops[::-1]


def span_per(ref, hyp, s, e, cost=hard):
    """Edits inside ref[s:e] (subs, deletions, and insertions between its first and last phone) over its length."""
    ops = align(ref, hyp, cost)
    edits, heard, inside = 0, [], False
    for k, (ri, hj) in enumerate(ops):
        if ri is not None:
            inside = s <= ri < e
            if inside:
                if hj is None:
                    edits += 1
                else:
                    heard.append(hyp[hj])
                    edits += cost(ref[ri], hyp[hj])
        elif inside and hj is not None:
            nxt = next((r for r, _ in ops[k + 1:] if r is not None), None)
            if nxt is not None and s <= nxt < e:  # an insertion inside the word
                edits += 1
                heard.append(hyp[hj])
    return edits / max(e - s, 1), heard


def ctc_viterbi(logp: np.ndarray, target: list[int], blank: int) -> list[int]:
    """Frame index range per target token from a Viterbi CTC alignment: returns, per token, its frames."""
    T = logp.shape[0]
    ext = [blank]
    for t in target:
        ext += [t, blank]
    S = len(ext)
    neg = -1e30
    dp = np.full((T, S), neg)
    bp = np.zeros((T, S), dtype=np.int32)
    dp[0, 0] = logp[0, ext[0]]
    if S > 1:
        dp[0, 1] = logp[0, ext[1]]
    for t in range(1, T):
        for s in range(S):
            best, arg = dp[t - 1, s], s
            if s >= 1 and dp[t - 1, s - 1] > best:
                best, arg = dp[t - 1, s - 1], s - 1
            if s >= 2 and ext[s] != blank and ext[s] != ext[s - 2] and dp[t - 1, s - 2] > best:
                best, arg = dp[t - 1, s - 2], s - 2
            dp[t, s] = best + logp[t, ext[s]]
            bp[t, s] = arg
    s = S - 1 if S == 1 or dp[T - 1, S - 1] >= dp[T - 1, S - 2] else S - 2
    path = [0] * T
    for t in range(T - 1, -1, -1):
        path[t] = s
        s = bp[t, s]
    frames = [[] for _ in target]
    for t, s in enumerate(path):
        if ext[s] != blank:
            frames[(s - 1) // 2].append(t)
    return frames


def cases(sets):
    out = []
    for root in sets:
        takes = json.loads((Path(root) / "takes.json").read_text("utf-8"))
        by_id = {t["id"]: t for t in takes}
        for t in takes:
            if t["kind"] in ("name_ok", "name_wrong"):
                out.append({"root": root, "id": t["id"], "bad": t["kind"] == "name_wrong", "lang": t["lang"],
                            "text": t["text"], "say": t["say"], "word": t["word"], "set": Path(root).name})
            elif t["kind"] == "mispronounced_name" and "spoken" in t:
                # the qa-word-check word set: the engine read a wrong respelling ("Zarry-thrust-ah" for "Zah-rah-thoos-trah");
                # the expected word is the reference's token where the spoken text differs, the good takes are the
                # same sentence read right (ids "<of>-A".."<of>-D")
                ref_w, spk_w = t["text"].split(), t["spoken"].split()
                k = next(i for i, (x, y) in enumerate(zip(ref_w, spk_w, strict=False)) if x != y)
                word = ref_w[k].strip(",.;:!?\"'")
                out.append({"root": root, "id": t["id"], "bad": True, "lang": t["lang"], "text": t["text"],
                            "say": word, "word": word, "set": Path(root).name})
                for g in takes:
                    if g["kind"] == "good" and g["id"].split("-")[0] == t.get("of") and g["text"] == t["text"] \
                            and not any(c["id"] == g["id"] and c["set"] == Path(root).name for c in out):
                        out.append({"root": root, "id": g["id"], "bad": False, "lang": g["lang"], "text": g["text"],
                                    "say": word, "word": word, "set": Path(root).name})
            elif t["id"] in EVAL_NAMES:
                frag, word = EVAL_NAMES[t["id"]]
                out.append({"root": root, "id": t["id"], "bad": True, "lang": t["lang"], "text": t["text"],
                            "say": word, "word": word, "set": Path(root).name})
                for gid in (i for i in by_id if i.startswith(frag + "-s")):
                    g = by_id[gid]
                    out.append({"root": root, "id": gid, "bad": False, "lang": g["lang"], "text": g["text"],
                                "say": word, "word": word, "set": Path(root).name})
    return out


def auc(pos, neg):
    """P(score of a bad case > score of a good case); ties count half."""
    if not pos or not neg:
        return None
    w = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg)
    return round(w / (len(pos) * len(neg)), 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--sets", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--device", default="cuda")
    a = ap.parse_args()
    import torch
    from transformers import AutoModelForCTC, AutoProcessor

    espeak_setup()
    used0 = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True).stdout.strip()
    t0 = time.perf_counter()
    proc = AutoProcessor.from_pretrained(a.model)
    model = AutoModelForCTC.from_pretrained(a.model).to(a.device).eval()
    load_s = time.perf_counter() - t0
    vocab = proc.tokenizer.get_vocab()
    blank = proc.tokenizer.pad_token_id
    cs = cases(a.sets.split(","))
    rows, oov = [], set()

    def heard(audio):
        x = proc(audio, sampling_rate=16000, return_tensors="pt").input_values.to(a.device)
        with torch.inference_mode():
            logits = model(x).logits[0].float()
        return torch.log_softmax(logits, -1).cpu().numpy()

    audio = {c["id"] + c["set"]: sf.read(str(Path(c["root"]) / "wav" / f"{c['id']}.wav"), dtype="float32")[0]
             for c in cs}
    for c in cs[:3]:
        heard(audio[c["id"] + c["set"]])
    times = []
    for rep in range(a.repeats):
        for c in cs:
            t1 = time.perf_counter()
            lp = heard(audio[c["id"] + c["set"]])
            ids = lp.argmax(-1)
            hyp = proc.batch_decode(ids[None, :])[0].split()
            times.append(time.perf_counter() - t1)
            if rep:
                continue
            k = c["text"].find(c["say"])
            pre, suf = c["text"][:k], c["text"][k + len(c["say"]):]
            p_pre, p_w, p_suf = phones(pre, c["lang"]), phones(c["say"], c["lang"]), phones(suf, c["lang"])
            ref = p_pre + p_w + p_suf
            s, e = len(p_pre), len(p_pre) + len(p_w)
            per, got = span_per(ref, hyp, s, e)
            per_soft, _ = span_per(ref, hyp, s, e, soft)
            known = [x for x in ref if x in vocab]
            oov |= {x for x in ref if x not in vocab}
            # GOP over the word's frames, from a Viterbi alignment of the in-vocabulary expected phones
            idx = [i for i, x in enumerate(ref) if x in vocab]
            frames = ctc_viterbi(lp, [vocab[ref[i]] for i in idx], blank)
            fw = [f for i, fr in zip(idx, frames, strict=True) if s <= i < e for f in fr]
            tok = {f: vocab[ref[i]] for i, fr in zip(idx, frames, strict=True) for f in fr}
            gop = float(np.mean([lp[f, tok[f]] - lp[f].max() for f in fw])) if fw else -99.0
            rest = [f for f in tok if f not in set(fw)]
            gop_rest = float(np.mean([lp[f, tok[f]] - lp[f].max() for f in rest])) if rest else 0.0
            full_per = sum(1 for r_, h_ in align(ref, hyp) if r_ is None or h_ is None or ref[r_] != hyp[h_]) \
                / max(len(ref), 1)
            rows.append({"set": c["set"], "id": c["id"], "bad": c["bad"], "lang": c["lang"], "word": c["word"],
                         "say": c["say"], "expected": " ".join(p_w), "heard": " ".join(got), "per": round(per, 3),
                         "per_soft": round(per_soft, 3),
                         "gop": round(gop, 3), "gop_rel": round(gop - gop_rest, 3),
                         "sentence_per": round(full_per, 3), "known": len(known),
                         "n": len(ref)})
    res = {"model": a.model, "load_s": round(load_s, 2), "median_take_s": round(statistics.median(times), 4),
           "torch_peak_alloc_mib": round(torch.cuda.max_memory_allocated() / 2**20) if a.device == "cuda" else None,
           "gpu_used_before_mib": used0, "oov_phones": sorted(oov), "rows": rows}
    summ = {}
    for name, sel in (("all", rows), ("heldout", [r for r in rows if r["set"] != "eval"]),
                      ("eval", [r for r in rows if r["set"] == "eval"]),
                      ("heldout_en", [r for r in rows if r["set"] != "eval" and r["lang"] == "en"])):
        bad = [r for r in sel if r["bad"]]
        ok = [r for r in sel if not r["bad"]]
        def best_split(key, sign=1, sel=sel, bad=bad, ok=ok):
            best = None
            for th in sorted({sign * r[key] for r in sel}):
                acc = (sum(sign * r[key] > th for r in bad) + sum(sign * r[key] <= th for r in ok)) / max(len(sel), 1)
                if best is None or acc > best[1]:
                    best = (round(sign * th, 3), round(acc, 3))
            return best
        summ[name] = {"n_bad": len(bad), "n_ok": len(ok),
                      "auc_per": auc([r["per"] for r in bad], [r["per"] for r in ok]),
                      "auc_gop": auc([-r["gop"] for r in bad], [-r["gop"] for r in ok]),
                      "auc_per_soft": auc([r["per_soft"] for r in bad], [r["per_soft"] for r in ok]),
                      "auc_gop_rel": auc([-r["gop_rel"] for r in bad], [-r["gop_rel"] for r in ok]),
                      "per_median_ok": statistics.median([r["per"] for r in ok]) if ok else None,
                      "per_median_bad": statistics.median([r["per"] for r in bad]) if bad else None,
                      "best_split": {"per": best_split("per"), "per_soft": best_split("per_soft"),
                                     "gop": best_split("gop", -1),
                                     "gop_rel": best_split("gop_rel", -1)},
                      "at_per_0.34": {"bad_caught": sum(r["per"] > 0.34 for r in bad), "ok_failed":
                                      sum(r["per"] > 0.34 for r in ok)}}
    res["summary"] = summ
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print("SUMMARY " + json.dumps({k: res[k] for k in ("load_s", "median_take_s", "torch_peak_alloc_mib",
                                                       "oov_phones")} | {"summary": summ}, ensure_ascii=False))


if __name__ == "__main__":
    main()
