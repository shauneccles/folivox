"""What a reader typed for their clip against what the QA Whisper heard in it, word by word.

CosyVoice 3 and Fish S2 line the clip's sound up with its transcript; a word typed that was not said (or said and not
typed) is carried into every fragment. The words are compared after the QA's own normalisation (folivox.qa.canonical:
numbers as words, no punctuation or case) and aligned with the QA word check's aligner (folivox.qa.words.align), so a
misheard word lines up with the word it stands for.

Every difference is listed. A difference is minor when it is function words only (the, of) or the words sound alike
(a homophone or an ASR spelling); anything else is major. Light: green with no difference, amber with minor ones
only, red with a major one. Languages written without spaces (zh, ja, ko) are compared by character: amber up to
MAX_CJK_CER (Whisper may write a homophone), red above.
"""
from __future__ import annotations

import difflib
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field

from folivox.voices.quality import Light

NO_SPACES = ("zh", "ja", "ko")
# calibrated 2026-12-01: the catalog's clean zh/ko clips hear at most 0.037; one swapped word 0.033-0.11
MAX_CJK_CER = 0.04


@dataclass(frozen=True)
class Diff:
    typed: str  # canonical words (characters for zh/ja/ko); "" when the clip says something not typed
    heard: str  # "" when a typed word was not heard
    major: bool


@dataclass
class Heard:
    heard: str
    diffs: list[Diff] = field(default_factory=list)
    light: Light = "green"
    reason: str | None = None  # why the words were not compared
    mergeable: bool = False  # merge() can take the differences one by one

    def to_json(self) -> dict:
        return {"heard": self.heard, "diffs": [asdict(d) for d in self.diffs], "light": self.light,
                "reason": self.reason, "mergeable": self.mergeable}

    @classmethod
    def from_json(cls, d: dict) -> Heard:
        return cls(d.get("heard", ""), [Diff(**x) for x in d.get("diffs", [])], d.get("light", "unknown"),
                   d.get("reason"), bool(d.get("mergeable")))


def _aligned(typed: str, heard: str, lang: str):
    """(typed tokens, heard tokens, what was heard without trailing hallucinations, the aligner's runs)."""
    from folivox.qa import canonical, strip_hallucinations
    from folivox.qa.words import align

    said = strip_hallucinations(" ".join((heard or "").split()), typed, lang)
    ref, hyp = canonical(typed, lang).split(), canonical(said, lang).split()
    return ref, hyp, said, align(ref, hyp, lang)


def compare(typed: str, heard: str, lang: str) -> Heard:
    from folivox.qa import canonical, cer, strip_hallucinations

    heard = " ".join((heard or "").split())
    if lang in NO_SPACES:
        said = strip_hallucinations(heard, typed, lang)
        a, b = canonical(typed, lang).replace(" ", ""), canonical(said, lang).replace(" ", "")
        ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
        diffs = [Diff(a[i1:i2], b[j1:j2], True) for op, i1, i2, j1, j2 in ops if op != "equal"]
        light: Light = "green" if not diffs else "amber" if cer(typed, said, lang) <= MAX_CJK_CER else "red"
        return Heard(heard, diffs, light)
    from folivox.qa.words import function_words, sounds_alike

    ref, hyp, _, runs = _aligned(typed, heard, lang)
    fn = function_words(lang)
    diffs = []
    for op, i1, i2, j1, j2 in runs:
        if op == "equal":
            continue
        r, h = ref[i1:i2], hyp[j1:j2]
        minor = all(w in fn for w in r + h) or bool(r and h and sounds_alike("".join(r), "".join(h), lang))
        diffs.append(Diff(" ".join(r), " ".join(h), not minor))
    light = "green" if not diffs else "red" if any(d.major for d in diffs) else "amber"
    return Heard(heard, diffs, light, mergeable=bool(diffs) and merge(typed, heard, lang, []) is not None)


_EDGE = re.compile(r"^(\W*)(.*?)(\W*)$", re.S)


def _word_of_token(text: str, lang: str, tokens: list[str]) -> tuple[list[str], list[int]] | None:
    """The text's words (split at spaces) and, for each canonical token, the word it comes from; None when the words'
    own tokens do not add up to the text's (a normalisation that reaches across words)."""
    from folivox.qa import canonical

    words, owner = text.split(), []
    for i, w in enumerate(words):
        owner += [i] * len(canonical(w, lang).split())
    joined = [t for w in words for t in canonical(w, lang).split()]
    return (words, owner) if joined == tokens else None


def merge(typed: str, heard: str, lang: str, use: Iterable[int]) -> str | None:
    """The typed transcript with the chosen differences (indices into compare(...).diffs) taken from what was heard.
    The typed words, numbers and punctuation stay wherever a difference is not taken. None for zh/ja/ko, or when the
    words cannot be lined up with their tokens."""
    if lang in NO_SPACES:
        return None
    ref, hyp, said, runs = _aligned(typed, heard, lang)
    tw, hw = _word_of_token(typed, lang, ref), _word_of_token(said, lang, hyp)
    if tw is None or hw is None:
        return None
    words, owner = list(tw[0]), tw[1]
    heard_words, heard_owner = hw
    chosen = set(use)
    edits = [r for r in runs if r[0] != "equal"]
    for k in sorted((k for k in chosen if 0 <= k < len(edits)), reverse=True):
        _, i1, i2, j1, j2 = edits[k]
        new = [_EDGE.match(w).group(2) for w in heard_words[heard_owner[j1]:heard_owner[j2 - 1] + 1]] if j2 > j1 else []
        if i2 > i1:
            a, b = owner[i1], owner[i2 - 1] + 1
            lead, _, _ = _EDGE.match(words[a]).groups()
            _, core, trail = _EDGE.match(words[b - 1]).groups()
            first_core = _EDGE.match(words[a]).group(2)
            if new:
                if first_core[:1].isupper() and new[0][:1].islower():
                    new[0] = new[0][:1].upper() + new[0][1:]
                new[0], new[-1] = lead + new[0], new[-1] + trail
            elif a > 0 and trail:
                words[a - 1] = words[a - 1] + trail.strip()
            words[a:b] = new
        elif new:  # words heard that were not typed
            at = owner[i1] if i1 < len(owner) else len(words)
            if at == len(words) and words:
                lead, core, trail = _EDGE.match(words[-1]).groups()
                words[-1] = lead + core
                new[-1] += trail
            words[at:at] = new
    return " ".join(words)
