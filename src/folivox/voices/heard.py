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
from dataclasses import asdict, dataclass, field

from folivox.voices.quality import Light

NO_SPACES = ("zh", "ja", "ko")
MAX_CJK_CER = 0.05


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

    def to_json(self) -> dict:
        return {"heard": self.heard, "diffs": [asdict(d) for d in self.diffs], "light": self.light,
                "reason": self.reason}

    @classmethod
    def from_json(cls, d: dict) -> Heard:
        return cls(d.get("heard", ""), [Diff(**x) for x in d.get("diffs", [])], d.get("light", "unknown"),
                   d.get("reason"))


def compare(typed: str, heard: str, lang: str) -> Heard:
    from folivox.qa import canonical, cer, strip_hallucinations

    heard = " ".join((heard or "").split())
    said = strip_hallucinations(heard, typed, lang)
    if lang in NO_SPACES:
        a, b = canonical(typed, lang).replace(" ", ""), canonical(said, lang).replace(" ", "")
        ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
        diffs = [Diff(a[i1:i2], b[j1:j2], True) for op, i1, i2, j1, j2 in ops if op != "equal"]
        light: Light = "green" if not diffs else "amber" if cer(typed, said, lang) <= MAX_CJK_CER else "red"
        return Heard(heard, diffs, light)
    from folivox.qa.words import align, function_words, sounds_alike

    ref, hyp = canonical(typed, lang).split(), canonical(said, lang).split()
    fn = function_words(lang)
    diffs = []
    for op, i1, i2, j1, j2 in align(ref, hyp, lang):
        if op == "equal":
            continue
        r, h = ref[i1:i2], hyp[j1:j2]
        minor = all(w in fn for w in r + h) or bool(r and h and sounds_alike("".join(r), "".join(h), lang))
        diffs.append(Diff(" ".join(r), " ".join(h), not minor))
    light = "green" if not diffs else "red" if any(d.major for d in diffs) else "amber"
    return Heard(heard, diffs, light)
