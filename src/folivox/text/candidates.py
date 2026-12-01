"""The readings a round of "Which sounds right?" offers. The first round: espeak-ng's reading, the spelling's, and the
spelling with its letters read another way or the stress elsewhere. Each later round: readings near the one the
person picked, ranked by how likely an English reader is to say the word that way, never one they heard already.

Near means one change: the stress elsewhere (and the spelling read again around it), the loud vowel, an unstressed
vowel, a consonant a letter could stand for, a final -es said "eez", a syllable more or less; or two of the likeliest
changes at once. A round takes at most two of one kind, so it always offers a real choice.
"""
from __future__ import annotations

from collections.abc import Callable

from folivox.text.readings import (
    ONSETS,
    VOWELS,
    Reading,
    Syl,
    espeak_reading,
    loud,
    respell,
    spelling_alternatives,
    spelling_reading,
)
from folivox.text.readings import syllabify as _syllabify

# the loud vowel said another way, most likely first
# (the letter's long or short sound first: ee/e, eye/i, ay/a, oo/u, oh/o)
LOUD = {"IY": ("EH", "AY", "IH"), "EH": ("IY", "EY", "AE", "IH"), "IH": ("AY", "IY", "EH"), "AY": ("IH", "IY", "EY"),
        "AE": ("EY", "AA", "EH", "AH"), "AA": ("AE", "OW", "AO", "AH"), "EY": ("AE", "EH", "IY"),
        "AH": ("UW", "AA", "UH", "AE"), "UW": ("AH", "UH", "OW"), "UH": ("UW", "AH"), "OW": ("AA", "AO", "UW"),
        "AO": ("AA", "OW"), "ER": ("EH", "IH"), "AW": ("OW", "AA"), "OY": ("OW",)}
# an unstressed vowel said another way
WEAK = {"IH": ("AH", "IY", "EH"), "AH": ("IH", "UW", "AA", "AE"), "IY": ("IH", "EY", "AY"), "UW": ("UH", "AH"),
        "UH": ("UW", "AH"), "AY": ("IH", "IY"), "EH": ("IH", "AH"), "AE": ("AH", "AA"), "AA": ("AH", "AE"),
        "EY": ("IH", "IY"), "OW": ("AH", "AA"), "ER": ("AH",), "AO": ("AH",), "AW": ("AH",), "OY": ("AH",)}
# a consonant a letter could stand for otherwise
CONS = {"K": ("HH", "CH"), "CH": ("K", "SH"), "SH": ("S", "CH", "K"), "S": ("Z", "SH"), "Z": ("S",), "JH": ("G", "ZH"),
        "G": ("JH",), "TH": ("T",), "DH": ("TH",), "HH": ("K",), "ZH": ("SH", "JH")}

PER_KIND = 2


def _with(r: Reading, k: int, syl: Syl, stress: int | None = None) -> Reading:
    syls = list(r.syls)
    syls[k] = syl
    return Reading(tuple(syls), r.stress if stress is None else stress)


def _from_phones(phones: list[str], stress_vowel: int) -> Reading:
    """A reading from phones; the stress on the vowel numbered ``stress_vowel`` (0-based among the vowels)."""
    at = [i for i, p in enumerate(phones) if p in VOWELS]
    return _syllabify(phones, at[min(stress_vowel, len(at) - 1)])


def _one_change(r: Reading, word: str | None) -> list[tuple[float, str, Reading]]:
    out: list[tuple[float, str, Reading]] = []
    n = len(r.syls)
    for k in range(n):  # the stress elsewhere
        if k != r.stress:
            out.append((1.2 + 0.3 * (abs(k - r.stress) - 1), "stress", Reading(r.syls, k)))
    if word:  # the spelling read again with the stress elsewhere, its letters read each way
        for letters in [{}, *spelling_alternatives(word)]:
            for k in range(n):
                if k == r.stress:
                    continue
                try:
                    s = spelling_reading(word, stress=k, letters=letters)
                except ValueError:
                    continue
                if len(s.syls) == n and _distance(s, r) <= 4:
                    out.append((0.9 + 0.3 * (abs(k - r.stress) - 1) + 0.02 * _distance(s, r), "stress", s))
        try:
            s = spelling_reading(word)
        except ValueError:
            s = None
        if s is not None and abs(len(s.syls) - n) == 1 and _distance(s, r) <= 4:  # the spelling: a syllable more, less
            out.append((1.0 + 0.02 * _distance(s, r), "syllable", s))
    for k, s in enumerate(r.syls):  # vowels
        table, kind, base = (LOUD, "loud", 1.0) if k == r.stress else (WEAK, "weak", 1.1)
        for i, v in enumerate(table.get(s.nucleus, ())):
            cheap = kind == "weak" and {s.nucleus, v} == {"IH", "AH"}
            out.append((1.05 if cheap else base + 0.4 * i, kind, _with(r, k, Syl(s.onset, v, s.coda))))
    phones = r.phones
    vowel_at = [i for i, p in enumerate(phones) if p in VOWELS]
    for i, p in enumerate(phones):  # consonants
        for j, q in enumerate(CONS.get(p, ())):
            alt = phones[:i] + [q] + phones[i + 1:]
            out.append((1.3 + 0.4 * j, "consonant", _from_phones(alt, r.stress)))
    w = (word or "").lower()
    if len(w) > 3 and w.endswith("es") and w[-3] not in "aeiouy" and n >= 2:  # a final -es said "eez"
        last = r.syls[-1]
        if last.nucleus != "IY" and last.coda in (("S",), ("Z",)):
            out.append((1.05, "letters", _with(r, n - 1, Syl(last.onset, "IY", ("Z",)))))
    for a, b in zip(vowel_at, vowel_at[1:], strict=False):  # a syllable more: a weak vowel inside a run of consonants
        run = phones[a + 1:b]
        if len(run) >= 2 and tuple(run) not in ONSETS:
            alt = phones[:a + 2] + ["AH"] + phones[a + 2:]
            stress = r.stress + (1 if vowel_at.index(a) < r.stress else 0)
            out.append((1.0, "syllable", _from_phones(alt, stress)))
    for k in range(1, n - 1):  # a syllable less: an unstressed one inside the word
        if k == r.stress:
            continue
        alt = phones[:vowel_at[k]] + phones[vowel_at[k] + 1:]
        if len([p for p in alt if p in VOWELS]) == n - 1:
            out.append((1.2, "syllable", _from_phones(alt, r.stress - (1 if k < r.stress else 0))))
    return out


def _distance(a: Reading, b: Reading) -> int:
    x, y = a.phones, b.phones
    d = list(range(len(y) + 1))
    for i, p in enumerate(x, 1):
        prev, d[0] = d[0], i
        for j, q in enumerate(y, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (p != q))
    return d[-1] + (a.stress != b.stress and len(a.syls) > 1)


def _ranked(pick: Reading, word: str | None) -> list[tuple[float, str, Reading]]:
    ones = sorted(_one_change(pick, word), key=lambda c: c[0])
    out = list(ones)
    seen = {pick.key()}
    firsts = []
    for c in ones:
        if c[2].key() not in seen and len(firsts) < 4:
            firsts.append(c)
            seen.add(c[2].key())
    for cost, _kind, first in firsts:  # two changes: the likeliest ones, one on top of another
        for cost2, _kind2, second in _one_change(first, word):
            if second.key() != pick.key():
                out.append((cost + cost2 - 0.6, "two", second))
    return sorted(out, key=lambda c: c[0])


def label(r: Reading) -> tuple[str, str]:
    """What a row shows a person: the respelling, and its loud part (shown when another row has the same respelling).
    Two readings with the same label can't be told apart on screen, so a round never offers both."""
    return respell(r), loud(r)


def _choose(ranked: list[tuple[float, str, Reading]], heard: set, n: int, shown: set = frozenset()) -> list[Reading]:
    out: list[Reading] = []
    kinds: dict[str, int] = {}
    keys, labels = set(heard), set(shown)
    for limit in (PER_KIND, n):
        for _cost, kind, r in ranked:
            if len(out) == n:
                return out
            if r.key() in keys or label(r) in labels or kinds.get(kind, 0) >= limit:
                continue
            out.append(r)
            keys.add(r.key())
            labels.add(label(r))
            kinds[kind] = kinds.get(kind, 0) + 1
    return out


def first_round(word: str, lang: str = "en", run: Callable[[str], str] | None = None, n: int = 3) -> list[Reading]:
    """The first readings to offer after "as written": espeak-ng's, the spelling's, the spelling with its letters read
    another way, the spelling with the stress on the other usual syllable, then the spelling's likeliest neighbours."""
    from folivox.qa.phonemes import Unavailable

    found: list[Reading] = []
    try:
        found.append(espeak_reading(word, lang, run=run))
    except (Unavailable, KeyError, ValueError):
        pass
    spelled = spelling_reading(word)
    found += [spelled, *(spelling_reading(word, letters=x) for x in spelling_alternatives(word))]
    n_syl = len(spelled.syls)
    if n_syl >= 3:  # the other usual place for the stress: the last syllable but one, or the one before it
        found.append(spelling_reading(word, stress=n_syl - 3 if spelled.stress == n_syl - 2 else n_syl - 2))
    out: list[Reading] = []
    for r in found:
        if r.key() not in {o.key() for o in out} and label(r) not in {label(o) for o in out}:
            out.append(r)
    if len(out) < n:
        out += _choose(_ranked(spelled, word), {o.key() for o in out}, n - len(out), {label(o) for o in out})
    return out[:n]


def more_like(pick: Reading, heard: set, n: int = 3, word: str | None = None,
              run: Callable[[str], str] | None = None, shown: set = frozenset()) -> list[Reading]:
    """Up to ``n`` readings near ``pick`` that the person hasn't heard (``heard``: ``Reading.key()`` values), none
    with the label of one shown before (``shown``: :func:`label` values) or of the pick."""
    return _choose(_ranked(pick, word), heard | {pick.key()}, n, set(shown) | {label(pick)})
