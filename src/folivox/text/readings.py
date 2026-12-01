"""Readings of a word: syllables of phones with a stress, as espeak-ng reads the word, as its spelling suggests, and
as plain respellings and ARPAbet for the lexicon. A person only ever sees the respelling.

Phones are ARPAbet symbols without the stress digit (``HH``, ``IY``); the stress is the reading's own, so an unstressed
``AH`` is a schwa and a stressed one the vowel of "cup", as in the lexicon's ARPAbet. espeak-ng is GPL-3.0: it runs as a
separate program, never imported (as in folivox.qa.phonemes).
"""
from __future__ import annotations

import functools
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

VOWELS = frozenset({"AA", "AE", "AH", "AO", "AW", "AY", "EH", "ER", "EY", "IH", "IY", "OW", "OY", "UH", "UW"})
CONSONANTS = frozenset({"B", "CH", "D", "DH", "F", "G", "HH", "JH", "K", "L", "M", "N", "NG", "P", "R", "S", "SH", "T",
                        "TH", "V", "W", "Y", "Z", "ZH"})
ONSETS = frozenset({("P", "L"), ("P", "R"), ("B", "L"), ("B", "R"), ("T", "R"), ("D", "R"), ("K", "L"), ("K", "R"),
                    ("K", "W"), ("G", "L"), ("G", "R"), ("F", "L"), ("F", "R"), ("TH", "R"), ("SH", "R"), ("S", "P"),
                    ("S", "T"), ("S", "K"), ("S", "M"), ("S", "N"), ("S", "L"), ("S", "W"), ("T", "W"), ("D", "W"),
                    ("B", "Y"), ("K", "Y"), ("F", "Y"), ("M", "Y"), ("P", "Y"), ("V", "Y"), ("HH", "Y")})

# Common English words whose last syllable is a rhyme to offer as a hint ("fee rhymes with see").
COMMON = ("father car star far hard part heart cat hat man can plan back day say may play rain same name bed red said "
          "head get let set ten men chef left best rest see tea me be he free tree green seen mean sit hit bit fit big "
          "this miss kiss in pin win my eye high buy fly time line nine mine like hot not got lot top stop go no so "
          "show home stone phone bone saw law raw ball call all moon soon food too new blue you put foot good book "
          "cup up but bus run sun fun her fur bird word third now how cow out town boy toy joy coin cliff gift lift "
          "nest west less mess dress pass glass class mass ice nice rice price us plus thus fuss ton done one won "
          "gun none been teen keen lean scene ease peace piece niece need seed read weed feed feet meet sweet street "
          "neat seat heat beat it kit lit wit tune dune june noon spoon room broom bloom deed mead tray grey they "
          "sky why die pie lie tie bar jar tar hum come some rum drum crumb sum tin fin bin thin skin twin den hen "
          "pen when then tan ban fan pan ran van bun nun pun rose nose those toes goes shows lane plain chain main "
          "rang sang bang king ring sing thing tough rough stuff puff cough off soft toss boss loss moss").split()


@dataclass(frozen=True)
class Syl:
    onset: tuple[str, ...]
    nucleus: str
    coda: tuple[str, ...] = ()

    @property
    def phones(self) -> list[str]:
        return [*self.onset, self.nucleus, *self.coda]


@dataclass(frozen=True)
class Reading:
    syls: tuple[Syl, ...]
    stress: int = 0

    @property
    def phones(self) -> list[str]:
        return [p for s in self.syls for p in s.phones]

    def key(self) -> tuple:
        """What makes two readings sound the same: the phones by syllable and the stress (none for one syllable)."""
        return tuple(tuple(s.phones) for s in self.syls), (self.stress if len(self.syls) > 1 else 0)


def syllabify(phones: list[str], stress_at: int | None = None) -> Reading:
    """Phones into syllables, each consonant run split so the next syllable starts with the longest onset English
    allows. ``stress_at``: the index (in ``phones``) of the stressed vowel; None: the first syllable."""
    idx = [i for i, p in enumerate(phones) if p in VOWELS]
    if not idx:
        raise ValueError("a reading needs a vowel")
    syls, start = [], 0
    for k, v in enumerate(idx):
        if k + 1 == len(idx):
            syls.append(Syl(tuple(phones[start:v]), phones[v], tuple(phones[v + 1:])))
            break
        between = phones[v + 1:idx[k + 1]]
        split = 0 if len(between) <= 1 else len(between) - (2 if tuple(between[-2:]) in ONSETS else 1)
        syls.append(Syl(tuple(phones[start:v]), phones[v], tuple(between[:split])))
        start = v + 1 + split
    stress = 0 if stress_at is None else next((k for k, v in enumerate(idx) if v >= stress_at), 0)
    return Reading(tuple(syls), stress)


# ---------------------------------------------------------------- ARPAbet

def to_arpabet(r: Reading) -> str:
    """"HH IH0 F IY1 S T AH0 S": the stressed vowel 1, every other vowel 0."""
    out = []
    for k, s in enumerate(r.syls):
        out += [*s.onset, s.nucleus + ("1" if k == r.stress else "0"), *s.coda]
    return " ".join(out)


def from_arpabet(text: str) -> Reading:
    """A reading from ARPAbet ("HH IH0 F IY1 S T AH0 S"); the first vowel marked 1 is the stress. Raises ValueError for
    a symbol that isn't ARPAbet, or no vowel."""
    phones, stress_at = [], None
    for sym in text.upper().split():
        base, digit = sym.rstrip("012"), sym[len(sym.rstrip("012")):]
        if not (base in VOWELS and len(digit) <= 1 or base in CONSONANTS and not digit):
            raise ValueError(f"not ARPAbet: {sym}")
        if digit == "1" and stress_at is None:
            stress_at = len(phones)
        phones.append(base)
    return syllabify(phones, stress_at)


# ---------------------------------------------------------------- espeak-ng

_IPA = {"aɪɚ": "AY ER", "aɪə": "AY AH", "aʊɚ": "AW ER", "aʊə": "AW AH", "iə": "IY AH", "ɪə": "IY AH", "eə": "EH",
        "ʊə": "UH", "əʊ": "OW", "oʊ": "OW", "eɪ": "EY", "aɪ": "AY", "aʊ": "AW", "ɔɪ": "OY", "ɑː": "AA", "iː": "IY",
        "uː": "UW", "ɔː": "AO", "ɜː": "ER", "aː": "AA", "eː": "EY", "oː": "OW", "tʃ": "CH", "dʒ": "JH", "n̩": "N",
        "l̩": "L", "əl": "AH L", "ɑ": "AA", "ɒ": "AA", "æ": "AE", "a": "AE", "ʌ": "AH", "ə": "AH", "ɐ": "AH",
        "ɚ": "ER", "ɝ": "ER", "ɜ": "ER", "ɛ": "EH", "e": "EY", "ɪ": "IH", "ᵻ": "IH", "i": "IY", "ɔ": "AO", "o": "OW",
        "ʊ": "UH", "u": "UW", "p": "P", "b": "B", "t": "T", "d": "D", "k": "K", "g": "G", "ɡ": "G", "f": "F",
        "v": "V", "θ": "TH", "ð": "DH", "s": "S", "z": "Z", "ʃ": "SH", "ʒ": "ZH", "h": "HH", "m": "M", "n": "N",
        "ŋ": "NG", "l": "L", "ɫ": "L", "r": "R", "ɹ": "R", "w": "W", "j": "Y", "ɾ": "T", "x": "K", "ç": "HH",
        "ʔ": ""}
_IPA_KEYS = sorted(_IPA, key=len, reverse=True)


def _espeak(word: str, lang: str) -> str:
    from folivox.qa.phonemes import _ESPEAK_VOICE, Unavailable

    exe = shutil.which("espeak-ng")
    if exe is None:
        raise Unavailable("espeak-ng is not installed")
    try:
        r = subprocess.run([exe, "-q", "-v", _ESPEAK_VOICE.get(lang, lang), "--ipa", "--sep= "],  # noqa: S603
                           input=word, capture_output=True, text=True, encoding="utf-8", timeout=20)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unavailable(f"espeak-ng failed: {e}") from e
    return r.stdout


@functools.lru_cache(maxsize=4096)
def _espeak_cached(word: str, lang: str) -> str:
    return _espeak(word, lang)


def espeak_reading(word: str, lang: str = "en", run: Callable[[str], str] | None = None) -> Reading:
    """espeak-ng's reading of the word (its dictionary, else its rules). ``run`` gives espeak-ng's ``--ipa --sep=" "``
    output for a word (tests record it); by default the program runs."""
    import re

    out = run(word) if run is not None else _espeak_cached(word, lang)
    phones: list[str] = []
    stress_at = None
    for tok in re.sub(r"\([a-z-]+\)", " ", out).split():
        primary = "ˈ" in tok
        tok = tok.replace("ˈ", "").replace("ˌ", "")
        i = 0
        while i < len(tok):
            key = next((k for k in _IPA_KEYS if tok.startswith(k, i)), None)
            if key is None:
                i += 1
                continue
            for p in _IPA[key].split():
                if primary and p in VOWELS and stress_at is None:
                    stress_at = len(phones)
                    primary = False
                phones.append(p)
            i += len(key)
    return syllabify(phones, stress_at)


# ---------------------------------------------------------------- the respelling a person sees

_OPEN = {"AA": "ah", "AE": "a", "AH": "uh", "EH": "eh", "EY": "ay", "IH": "ih", "IY": "ee", "AO": "aw", "OW": "oh",
         "UH": "u", "UW": "oo", "AY": "y", "AW": "ow", "OY": "oy"}
_CLOSED = {**_OPEN, "EH": "e", "IH": "i"}
_CONS = {"TH": "th", "DH": "th", "SH": "sh", "ZH": "zh", "CH": "ch", "JH": "j", "NG": "ng", "Y": "y", "HH": "h"}


def _letters(phones) -> str:
    return "".join(_CONS.get(p, p.lower()) for p in phones)


def _syllable(s: Syl, stressed: bool, carry: str = "") -> str:
    onset, coda = carry + _letters(s.onset), _letters(s.coda)
    if s.nucleus == "ER":
        v = "ur" if stressed else "er"
    elif s.nucleus == "AH":
        v = "u" if stressed and coda else "uh"
    elif s.nucleus == "AY":
        v = "eye" if not onset else ("ie" if coda else "y")
    else:
        v = (_CLOSED if coda else _OPEN)[s.nucleus]
    if onset.endswith("g") and v[:1] in "eiy":
        onset += "h"  # "ghee", not "jee"
    return onset + v + coda


def loud(r: Reading) -> str:
    """The loud part of a reading as its respelling writes it ("fee" in hih-fee-stuhs): what tells two readings apart
    that differ only in stress, since a respelling carries no stress mark."""
    parts = respell(r).split("-")
    return parts[r.stress] if len(parts) == len(r.syls) else parts[min(r.stress, len(parts) - 1)]


def respell(r: Reading) -> str:
    """The reading as a plain respelling: syllables joined by hyphens, no stress mark ("hih-fee-stuhs")."""
    out, carry = [], ""
    for k, s in enumerate(r.syls):
        if s.nucleus == "AY" and s.coda and k + 1 < len(r.syls):  # "kly-tuhm", not "kliet-uhm"
            out.append(_syllable(Syl(s.onset, s.nucleus), k == r.stress, carry))
            carry = _letters(s.coda)
            continue
        out.append(_syllable(s, k == r.stress, carry))
        carry = ""
    return "-".join(out)


# ---------------------------------------------------------------- a reading from the spelling (classical names)

_VOWEL_DIGRAPHS = {"ae": "IY", "oe": "IY", "ei": "AY", "au": "AO", "ou": "UW", "ai": "AY", "ee": "IY", "oo": "UW"}
_CONS_DIGRAPHS = {"sch": "S K", "ph": "F", "ch": "K", "th": "TH", "rh": "R", "sh": "SH", "gh": "G", "ck": "K",
                  "qu": "K W"}
# letters an English reader could say another way, and the other ways, most likely first
_OTHERWISE = {"sch": ("SH",), "ch": ("HH", "CH")}
_LETTER = {"b": "B", "d": "D", "f": "F", "h": "HH", "j": "JH", "k": "K", "l": "L", "m": "M", "n": "N", "p": "P",
           "q": "K", "r": "R", "s": "S", "t": "T", "v": "V", "w": "W", "z": "Z"}
_LONG = {"a": "EY", "e": "IY", "i": "AY", "o": "OW", "u": "UW", "y": "AY"}
_SHORT = {"a": "AE", "e": "EH", "i": "IH", "o": "AA", "u": "AH", "y": "IH"}
_REDUCED = {"a": "AH", "e": "IH", "i": "IH", "o": "AH", "u": "AH", "y": "IH"}
_FINAL = {"a": "AH", "e": "IY", "i": "IY", "o": "OW", "u": "UW", "y": "IY"}
_V = "aeiouy"


def _units(w: str, letters: dict[str, str]) -> list[tuple[str, str]]:
    """(phones or a vowel letter, "c" | "v" | "d"): consonants, vowel letters, vowel digraphs (and er, ir, ur, yr
    before a consonant, said as one sound)."""
    clusters = {**_CONS_DIGRAPHS, **letters}
    units: list[tuple[str, str]] = []
    i = 0
    while i < len(w):
        two, c, nxt = w[i:i + 2], w[i], w[i + 1:i + 2]
        cluster = next((k for k in sorted(clusters, key=len, reverse=True) if w.startswith(k, i)), None)
        if two == "eu":
            units += [("Y", "c"), ("UW", "d")]
            i += 2
        elif two in _VOWEL_DIGRAPHS:
            units.append((_VOWEL_DIGRAPHS[two], "d"))
            i += 2
        elif cluster is not None:
            units += [(p, "c") for p in clusters[cluster].split()]
            i += len(cluster)
        elif c in "eiuy" and nxt == "r" and (i + 2 == len(w) or w[i + 2] not in _V + "r") and i > 0:
            units.append(("ER", "d"))
            i += 2
        elif len(two) == 2 and two[0] == two[1] and c not in _V:
            i += 1  # a doubled consonant is said once
        elif c == "h" and i > 0 and w[i - 1] in _V and nxt not in tuple(_V):
            i += 1  # ah, oh: the h is silent
        else:
            if c in "aeiou" or (c == "y" and not (i == 0 and nxt in tuple(_V))):
                units.append((c, "v"))
            elif c == "y":
                units.append(("Y", "c"))
            elif c == "c":
                units.append(("S" if nxt in ("e", "i", "y") else "K", "c"))
            elif c == "g":
                units.append(("JH" if nxt in ("e", "i", "y") else "G", "c"))
            elif c == "x":
                units += [("Z", "c")] if i == 0 else [("K", "c"), ("S", "c")]
            elif c in _LETTER:
                units.append((_LETTER[c], "c"))
            i += 1
    return units


_FOLD = {"æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ð": "th", "Ð": "Th", "þ": "th", "Þ": "Th", "ø": "o", "Ø": "O",
         "ß": "ss", "ł": "l", "Ł": "L", "đ": "d", "ı": "i"}


def _fold(word: str) -> str:
    """Letters outside English as an English reader takes them: accents off (Zoë → Zoe), æ → ae, ð and þ → th."""
    import unicodedata

    out = []
    for c in "".join(_FOLD.get(c, c) for c in word):
        parts = unicodedata.normalize("NFKD", c)
        if "\u0308" in parts:  # a diaeresis: the vowel is said on its own (Zo-ë), never as a pair with the one before
            out.append("-")
        out += [p for p in parts if not unicodedata.combining(p)]
    return "".join(out)


def spelling_alternatives(word: str) -> list[dict[str, str]]:
    """The other ways an English reader could say the word's letters ([{"ch": "HH"}, {"ch": "CH"}]), for
    ``spelling_reading(word, letters=...)``; the first letter group that has any."""
    w = word.lower()
    for cluster in sorted(_OTHERWISE, key=len, reverse=True):
        if cluster in w:
            return [{cluster: p} for p in _OTHERWISE[cluster]]
    return []


def spelling_reading(word: str, stress: int | None = None, letters: dict[str, str] | None = None) -> Reading:
    """A reading from the letters with the English rules for classical names: ph = f, ch = k, ae = ee, er before a
    consonant one sound, a final e said (Persephone), c and g soft before e, i, y, a final -es after a consonant said
    "eez" (Thucydides). The stress goes on the last syllable but one when it is heavy, else the one before (the
    Latin rule), unless ``stress`` says where. A stressed vowel is long before another vowel (Iphigenia), and short
    in any syllable but the last in a word of three or more (Thu-CYD-i-des, koo-HULL-in). Unstressed: an i, u or y
    opening the word after a consonant stays long (Ti-RE-si-as), an i or e before a vowel is "ee", the rest are
    reduced, a final closed syllable too.
    ``letters`` reads a letter group another way ({"ch": "HH"})."""
    import re

    w = re.sub(r"['’]s$", "", _fold(word).lower().strip("'’*"))
    units = _units(w, letters or {})
    vowels = [k for k, (_, t) in enumerate(units) if t != "c"]
    if not vowels:
        return syllabify([u for u, _ in units] + ["AH"])
    n = len(vowels)
    after = [len([u for u in units[k + 1:(vowels[p + 1] if p + 1 < n else len(units))]]) for p, k in enumerate(vowels)]
    hiatus = [after[p] == 0 and p + 1 < n for p in range(n)]
    heavy = [units[k][1] == "d" or after[p] >= 2 for p, k in enumerate(vowels)]
    if stress is None:
        stress = (n - 2 if heavy[n - 2] else n - 3) if n >= 3 else 0
    if not 0 <= stress < n:
        raise ValueError("no such syllable")
    nuclei = []
    for p, k in enumerate(vowels):
        u, t = units[k]
        last = p + 1 == n
        if t == "d":
            v = "IH" if last and after[p] and p != stress and u in ("AY", "EY") else u  # Cuchu-lain: "lin"
        elif p == stress:
            if hiatus[p]:
                v = _LONG[u] if u in "iy" else ("IY" if u == "e" else _LONG[u])
            elif last:
                v = _SHORT[u] if after[p] else _FINAL[u]
            else:
                v = _SHORT[u] if after[p] >= 2 or n >= 3 else _LONG[u]
        elif last:
            v = _REDUCED[u] if after[p] else _FINAL[u]
        elif hiatus[p] and u in "iey":
            v = "IY"
        elif p == 0 and p < stress and k > 0 and u in "iuy" and after[p] <= 1:
            v = _LONG[u]
        else:
            v = _REDUCED[u]
        nuclei.append(v)
    phones = []
    for p, k in enumerate(vowels):
        phones += [units[j][0] for j in range((vowels[p - 1] + 1) if p else 0, k)]
        phones.append(nuclei[p])
    phones += [units[j][0] for j in range(vowels[-1] + 1, len(units))]
    if n >= 2 and re.search(r"[^aeiouy]es$", w) and phones[-2:] in (["IH", "S"], ["EH", "S"]):
        phones[-2:] = ["IY", "Z"]
    r = syllabify(phones)
    return Reading(r.syls, stress)


# ---------------------------------------------------------------- rhymes and syllable chips

_RHYMES: dict = {}


def _rhymes(run: Callable[[str], str] | None) -> dict[tuple, str]:
    """The rhyme table, kept once it holds something: a studio without espeak-ng yet gets hints once it is there."""
    if run in _RHYMES:
        return _RHYMES[run]
    from folivox.qa.phonemes import Unavailable

    out: dict[tuple, str] = {}
    for w in COMMON:
        try:
            last = espeak_reading(w, run=run).syls[-1]
        except (Unavailable, ValueError, KeyError):
            continue
        out.setdefault((last.nucleus, last.coda, last.onset), w)
        out.setdefault((last.nucleus, last.coda), w)
    if out:
        _RHYMES[run] = out
    return out


_rhymes.cache_clear = _RHYMES.clear  # type: ignore[attr-defined]


def hint(r: Reading, run: Callable[[str], str] | None = None) -> str:
    """The loud syllable and a common word that rhymes with it ("fee rhymes with see"); "" when none does."""
    s = r.syls[r.stress]
    table = _rhymes(run)
    w = table.get((s.nucleus, s.coda, s.onset)) or table.get((s.nucleus, s.coda))
    return f"{_syllable(s, True)} rhymes with {w}" if w else ""


SOUNDS = (("ah", "AA", "father"), ("a", "AE", "cat"), ("ay", "EY", "day"), ("e", "EH", "bed"), ("ee", "IY", "see"),
          ("i", "IH", "sit"), ("eye", "AY", "my"), ("oh", "OW", "go"), ("aw", "AO", "saw"), ("oo", "UW", "moon"),
          ("u", "UH", "put"), ("uh", "AH", "cup"), ("ur", "ER", "her"), ("ow", "AW", "now"), ("oy", "OY", "boy"))
CONSONANT_SOUNDS = {"K": (("k", "K", "kite"), ("ch", "CH", "chair"), ("h", "HH", "hat")),
                    "CH": (("ch", "CH", "chair"), ("k", "K", "kite"), ("sh", "SH", "ship"), ("h", "HH", "hat")),
                    "S": (("s", "S", "sun"), ("z", "Z", "zoo"), ("sh", "SH", "ship")),
                    "Z": (("z", "Z", "zoo"), ("s", "S", "sun")),
                    "JH": (("j", "JH", "jam"), ("g", "G", "go")), "G": (("g", "G", "go"), ("j", "JH", "jam")),
                    "TH": (("th", "TH", "thin"), ("t", "T", "top")),
                    "SH": (("sh", "SH", "ship"), ("ch", "CH", "chair"), ("k", "K", "kite")),
                    "HH": (("h", "HH", "hat"), ("k", "K", "kite"))}


def _choice(say: str, value: str, as_in: str) -> dict:
    return {"say": say, "value": value, "as_in": as_in}


def chips(r: Reading, run: Callable[[str], str] | None = None) -> dict:
    """The reading as syllable chips: each syllable's letters, its vowel and the vowels to choose from, the consonants
    a letter could stand for otherwise; the loud syllable; the respelling and the ARPAbet."""
    syls = []
    for k, s in enumerate(r.syls):
        syls.append({"text": _syllable(s, False), "vowel": s.nucleus, "sounds": [_choice(*c) for c in SOUNDS],
                     "consonants": [{"at": f"{k}:{where}{j}", "now": p,
                                     "choices": [_choice(*c) for c in CONSONANT_SOUNDS[p]]}
                                    for where, seq in (("onset", s.onset), ("coda", s.coda))
                                    for j, p in enumerate(seq) if p in CONSONANT_SOUNDS]})
    return {"syllables": syls, "stress": r.stress, "say": respell(r), "phonemes": to_arpabet(r), "hint": hint(r, run)}


def build(r: Reading, stress: int | None = None, vowels: dict[int, str] | None = None,
          consonants: dict[str, str] | None = None) -> Reading:
    """The reading with the chips' changes: the loud syllable, a syllable's vowel ({2: "IH"}), a consonant
    ({"1:onset0": "CH"}). Raises ValueError for a change that doesn't fit the reading."""
    syls = list(r.syls)
    for k, v in (vowels or {}).items():
        if v not in VOWELS or not 0 <= k < len(syls):
            raise ValueError("no such vowel")
        syls[k] = Syl(syls[k].onset, v, syls[k].coda)
    for at, p in (consonants or {}).items():
        k_text, _, where = at.partition(":")
        k, part, j = int(k_text), where.rstrip("0123456789"), int(where[len(where.rstrip("0123456789")):] or -1)
        if p not in CONSONANTS or part not in ("onset", "coda") or not 0 <= k < len(syls):
            raise ValueError("no such consonant")
        seq = list(getattr(syls[k], part))
        if not 0 <= j < len(seq):
            raise ValueError("no such consonant")
        seq[j] = p
        s = syls[k]
        syls[k] = Syl(tuple(seq), s.nucleus, s.coda) if part == "onset" else Syl(s.onset, s.nucleus, tuple(seq))
    st = r.stress if stress is None else stress
    if not 0 <= st < len(syls):
        raise ValueError("no such syllable")
    return Reading(tuple(syls), st)
