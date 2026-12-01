"""Verdicts of the word-level check against the CER check, from recorded transcripts (qa-word-check, 2026-12-01).

CPU only: reads transcripts that qa_bench.py (the perf-qa set) or qa_word_bench.py (the new takes) recorded, and gives
each take a verdict at each QA level, before (CER and rate penalty, folivox.qa.score) and after (plus
folivox.qa.words). Must-hear words come from the take's lexicon (Words to check entries), the set's names (words
capitalised in mid-sentence and never in lower case anywhere in the set, as folivox.text.names finds a book's), and
the fragment itself.

    python scripts/perf/qa/qa_word_eval.py RESULTS.json[:VARIANT[:PASS]] ... [--json OUT] [--show]
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict

LEVELS = {"low": 0.14, "standard": 0.10, "high": 0.07}
_WORD = re.compile(r"[^\W\d_](?:[^\W\d_]|['’\-][^\W\d_])*", re.UNICODE)


def set_names(texts: list[str]) -> list[str]:
    """Names of a set of fragments taken as one book: what folivox.text.names.candidates finds, at any count."""
    from folivox.text.names import _COMMON, _POSSESSIVE, _SENTENCE_START, LOOKBEHIND

    cap, low = Counter(), Counter()
    for text in texts:
        for m in _WORD.finditer(text):
            w = _POSSESSIVE.sub("", m.group(0))
            if len(w) < 3:
                continue
            if w[0].isupper() and not w.isupper():
                if not _SENTENCE_START.search(text[max(0, m.start() - LOOKBEHIND):m.start()]):
                    cap[w] += 1
            elif w[0].islower():
                low[w] += 1
    return sorted(w for w, n in cap.items()
                  if w.lower() not in _COMMON and low[w.lower()] <= 0.1 * (n + low[w.lower()]))


def names_for(takes: list[dict]) -> list[str]:
    """The set's names: as a book's names finder would list them, plus the word set's own list (qa_word_evalset.json
    "names"), since a name that opens every sentence it is in here would occur mid-sentence in a real book."""
    from pathlib import Path

    names = set_names(sorted({t.get("orig", t["text"]) for t in takes}))
    if any("orig" in t for t in takes):
        data = json.loads((Path(__file__).with_name("qa_word_evalset.json")).read_text(encoding="utf-8"))
        names = sorted(set(names) | set(data.get("names", ())))
    return names


def lexicon_of(pairs):
    from folivox.text.pronounce import Lexicon

    lex = Lexicon()
    for word, say in pairs or ():
        lex = lex.with_entry(word, say)
    return lex


def judge(take: dict, hyp: str, names, lexicon=None, second=None):
    """Verdicts before and after at each level. ``second``: (how, data) for a second pass on a take that fails at
    high only for must-hear words: ("prompt", the transcript with the words as initial_prompt) or ("window", the
    word windows transcribed alone)."""
    from folivox.qa import canonical, score, threshold_for
    from folivox.qa import words as W

    text, lang = take["text"], take["lang"]
    sc = score(text, hyp, take["dur"], lang)
    lex = lexicon_of(take.get("lexicon")) if lexicon is None else lexicon
    must = W.must_hear(text, lang, lex, names)
    listed = W.listed(text, lang, lex)
    rep = W.check(text, hyp, lang, must)
    out = {}
    for lvl, base in LEVELS.items():
        # before: the CER and rate score alone; after: the score a render gives at this level (word check, listed
        # words as their spelling or respelling, must-hear words at high)
        limit = threshold_for(text, base, lang)
        after = score(text, hyp, take["dur"], lang, lvl, must if lvl == "high" else listed)
        out[lvl] = {"before": sc <= limit, "after": after <= limit}
    out["high"]["second"] = False
    if second and out["high"]["before"] and not out["high"]["after"] and not rep.errors and rep.missed:
        how, data = second
        out["high"]["second"] = True
        if how == "prompt" and data is not None:
            rep2 = W.check(text, data, lang, must)
            out["high"]["after"] = (score(text, data, take["dur"], lang) <= threshold_for(text, LEVELS["high"], lang)
                                    and rep2.count("high") == 0)
        elif how == "window" and data:
            def rescued(word):
                return any(" ".join(w["tokens"]) == word and W._heard(
                    next(m for m in must if " ".join(m.tokens) == word), canonical(w["hyp"], lang).split(), lang)
                    for w in data)
            out["high"]["after"] = all(rescued(word) for word, _ in rep.missed)
    return sc, rep, must, out


def all_heard_alone(take: dict, windows: list[dict], names) -> bool:
    """Whether every must-hear word of the take is heard, strictly, in its window transcribed on its own."""
    from folivox.qa import canonical
    from folivox.qa import words as W

    must = {" ".join(m.tokens): m for m in W.must_hear(take["text"], take["lang"], lexicon_of(take.get("lexicon")),
                                                       names)}
    for w in windows:
        m = must.get(" ".join(w["tokens"]))
        if m is not None and not W._heard(m, canonical(w["hyp"], take["lang"]).split(), take["lang"]):
            return False
    return True


def load(spec: str):
    path, _, rest = spec.partition(":")
    variant, _, p = rest.partition(":")
    res = json.load(open(path, encoding="utf-8"))
    v = res["variants"][variant or next(iter(res["variants"]))]
    rows = v["passes"][int(p or 0)]["rows"]
    return res["takes"], rows, res


def group(t: dict) -> str:
    if t["expect"] == "pass" or (t["kind"] == "good"):
        if t["lang"] != "en":
            return "good non-English"
        return "good title" if len(t["text"]) < 40 else "good full"
    return t["kind"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="+")
    ap.add_argument("--json")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--second", choices=("prompt", "window"), help="second pass for a must-hear word not heard")
    ap.add_argument("--alone", help="qa_word_window.py output: at high, a must-hear word must also be heard in its "
                    "window transcribed alone")
    ap.add_argument("--strict-letters", type=int, help="override folivox.qa.words.STRICT_LETTERS")
    a = ap.parse_args()
    if a.strict_letters:
        from folivox.qa import words as W

        W.STRICT_LETTERS = a.strict_letters
    table = defaultdict(lambda: defaultdict(Counter))
    seconds = Counter()
    alone = json.load(open(a.alone, encoding="utf-8")) if a.alone else None
    dump = []
    for spec in a.results:
        takes, rows, res = load(spec)
        sets = defaultdict(list)
        for t in takes:
            sets[t.get("set", "")].append(t)
        names = {s: names_for(ts) for s, ts in sets.items()}
        for t in takes:
            if t["id"] not in rows:
                continue
            hyp = rows[t["id"]]["hyp"]
            second = None
            if a.second == "prompt":
                second = ("prompt", res["variants"]["prompt"]["passes"][0]["rows"].get(t["id"], {}).get("hyp"))
            elif a.second == "window":
                second = ("window", res.get("windows", {}).get(t["id"]))
            sc, rep, must, v = judge(t, hyp, names[t.get("set", "")], second=second)
            if alone is not None and v["high"]["after"]:
                v["high"]["after"] = all_heard_alone(t, alone.get(t["id"]) or [], names[t.get("set", "")])
            seconds[group(t)] += v["high"]["second"]
            g = group(t)
            for lvl in LEVELS:
                for when in ("before", "after"):
                    table[g][(lvl, when)]["pass" if v[lvl][when] else "fail"] += 1
            dump.append({"id": t["id"], "group": g, "expect": t["expect"], "score": sc, "errors": rep.errors,
                         "missed": rep.missed, "must": [" ".join(m.tokens) for m in must], "v": v, "hyp": hyp})
            if a.show and (rep.errors or rep.missed):
                print(f"{t['id']:<22} {g:<20} errors={rep.errors} missed={rep.missed}")
    head = " ".join(f"{lvl[:3]}:{w[:3]}".rjust(9) for lvl in LEVELS for w in ("before", "after"))
    print(f"{'group':<22}{'n':>4} " + head)
    for g in sorted(table):
        n = sum(table[g][("low", "before")].values())
        good = g.startswith("good")
        cells = []
        for lvl in LEVELS:
            for when in ("before", "after"):
                c = table[g][(lvl, when)]
                cells.append(f"{c['fail']}/{n}".rjust(9))
        print(f"{g:<22}{n:>4} " + " ".join(cells) + ("   (fails = false fails)" if good else "   (fails = caught)"))
    if a.second:
        print("second passes (takes):", dict(seconds))
    if a.json:
        json.dump(dump, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
