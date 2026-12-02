"""Deeper trial 2026-12-03: where a model's word errors come from. For each fragment, the source and Whisper's transcript
(both normalised: lower case, punctuation off, hyphens split) are aligned word by word (difflib); every reference word
substituted or dropped, and every word inserted, is put in one class:
  whole:  the fragment failed as a whole (WER over 50 %: a hallucinated or babbled take), counted apart;
  end / start: within the fragment's last or first two words (dropped endings, a word added at the end);
  name:   a proper noun (capitalised in the chapter away from a sentence start: Adler, Trincomalee, Bohemia);
  number: digits, number words and ordinals;
  other.
    PYTHONPATH=xall/src python wer_breakdown.py FRAGMENTS.json OUT.json RUN_DIR[=LABEL] ...     (RUN_DIR/MODEL/VOICE/rows.jsonl)
"""
import collections
import difflib
import json
import re
import sys
from pathlib import Path

NUM = set("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
          "eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million first second "
          "third fourth fifth sixth seventh eighth ninth tenth twentieth half quarter".split())


def norm(s):
    try:  # Folivox's own canonical form (numbers as words, punctuation off), as the trial's WER uses
        from folivox.qa import canonical
        return canonical(s, "en").split()
    except ImportError:
        pass
    s = s.replace("\u2014", " ").replace("-", " ").replace("\u2019", "'")
    return [w for w in re.sub(r"[^\w' ]+", " ", s.lower()).split() if w.strip("'")]


def names_in(frags):
    caps, lower = collections.Counter(), set()
    for f in frags:
        for sent in re.split(r"(?<=[.!?\u201d\"])\s+", f["source"]):
            ws = re.findall(r"[\w']+", sent)
            for i, w in enumerate(ws):
                if w[0].isupper() and i > 0 and w not in ("I", "I'm", "I've", "I'll", "I'd"):
                    caps[w.lower()] += 1
                elif w[0].islower():
                    lower.add(w.lower())
    return {w for w in caps if w not in lower}


def classify(ref, hyp, names):
    out = []
    sm = difflib.SequenceMatcher(a=ref, b=hyp, autojunk=False)
    n = len(ref)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        refs, hyps = ref[i1:i2], hyp[j1:j2]
        for k, w in enumerate(refs or [None] * len(hyps)):
            pos = i1 + k if refs else i1
            word = w if w is not None else hyps[k]
            if pos >= n - 2:
                cls = "end"
            elif pos < 2:
                cls = "start"
            elif word.strip("'s") in names or word in names:
                cls = "name"
            elif word.isdigit() or word in NUM:
                cls = "number"
            else:
                cls = "other"
            out.append({"op": op if refs else "insert", "cls": cls, "ref": " ".join(refs), "hyp": " ".join(hyps)})
            if not refs:
                break
    return out


def main():
    frags = json.loads(Path(sys.argv[1]).read_text("utf-8"))["fragments"]
    by_id = {f["id"]: f for f in frags}
    names = names_in(frags)
    res = {}
    for arg in sys.argv[3:]:
        d, _, label = arg.partition("=")
        for rows_path in sorted(Path(d).glob("*/*/rows.jsonl")):
            model, voice = rows_path.parent.parent.name, rows_path.parent.name
            if model.startswith("_"):
                continue
            key = f"{label or model}:{voice}"
            cnt, ex, whole, words = collections.Counter(), collections.defaultdict(list), [], 0
            for ln in rows_path.read_text("utf-8").splitlines():
                r = json.loads(ln)
                f = by_id.get(r["id"])
                if not f:
                    continue
                try:
                    from folivox.qa import strip_hallucinations
                    h = strip_hallucinations(r.get("hyp") or "", f["source"], "en")
                except ImportError:
                    h = r.get("hyp") or ""
                ref, hyp = norm(f["source"]), norm(h)
                words += len(ref)
                errs = classify(ref, hyp, names)
                if r.get("wer", 0) > 0.5:
                    whole.append({"id": r["id"], "wer": r["wer"], "source": f["source"][:80], "hyp": (r.get("hyp") or "")[:80]})
                    cnt["whole"] += len(errs)
                    continue
                for e in errs:
                    cnt[e["cls"]] += 1
                    if len(ex[e["cls"]]) < 12:
                        ex[e["cls"]].append(f'{r["id"]}: {e["ref"]!r} -> {e["hyp"]!r}')
            res[key] = {"ref_words": words, "errors": dict(cnt), "error_rate_by_class": {k: round(v / words, 5) for k, v in cnt.items()},
                        "whole_fragment_failures": whole, "examples": ex}
    Path(sys.argv[2]).write_text(json.dumps(res, indent=1, ensure_ascii=False), "utf-8")
    for k, v in res.items():
        print(k, v["ref_words"], v["errors"], [w["id"] for w in v["whole_fragment_failures"]])


if __name__ == "__main__":
    main()
