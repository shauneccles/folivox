"""Where a word is used in a book: the sentences that say it, a few of them picked to listen to, and each found again
from its id, so a request names a sentence and never carries the book's text.

An id is ``c<chapter>.b<block>.<offset>``: the chapter (as ``Book.chapters`` numbers them from 0), the block in it,
and where the passage starts in the block's text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SHORT = 60  # a sentence shorter than this is said after the one before it, for natural prosody
LONG = 260  # a sentence longer than this is cut to the clauses around the word
AIM = 140  # the length of passage the picks prefer
_ID = re.compile(r"c(\d+)\.b(\d+)\.(\d+)")


def pattern(word: str) -> re.Pattern:
    """The word as a whole word in any case, with 's, s', s or es after it."""
    stem = re.escape(word.strip().rstrip("*"))
    return re.compile(rf"(?<![\w'’])({stem})(?:['’]s|s['’]?|es)?(?![\w])", re.IGNORECASE)


@dataclass
class Use:
    id: str
    chapter: int
    lead: str  # the sentence said before, when the one with the word is short ("" otherwise)
    before: str  # the passage up to the word
    word: str  # the word as the book writes it there, ending included
    after: str  # the passage after the word

    @property
    def text(self) -> str:
        return " ".join(p for p in (self.lead, f"{self.before}{self.word}{self.after}") if p)


def _spans(text: str, lang: str) -> list[tuple[int, int]]:
    from folivox.text.chunk import sentences

    out, at = [], 0
    for s in sentences(text, lang):
        s = s.strip()
        i = text.find(s, at) if s else -1
        if i < 0:
            continue
        out.append((i, i + len(s)))
        at = i + len(s)
    return out or [(0, len(text))]


def _block_uses(text: str, chapter: int, block: int, pat: re.Pattern, lang: str) -> list[Use]:
    out = []
    spans = _spans(text, lang)
    for k, (a, e) in enumerate(spans):
        m = pat.search(text, a, e)
        if m is None:
            continue
        s0, s1 = a, e
        if e - a > LONG:
            s0 = max(a, *(text.rfind(c, a, m.start()) + 1 for c in ",;"))
            cuts = [i for i in (text.find(c, m.end(), e) for c in ",;") if i >= 0]
            s1 = min(cuts) + 1 if cuts else e
            # no comma near enough: cut at a space, about LONG / 2 each side of the word
            if m.start() - s0 > LONG // 2:
                s0 = max(s0, text.find(" ", m.start() - LONG // 2, m.start()) + 1)
            if s1 - m.end() > LONG // 2:
                s1 = min(s1, text.rfind(" ", m.end(), m.end() + LONG // 2) if " " in text[m.end():m.end() + LONG // 2]
                         else s1)
            while s0 < m.start() and text[s0].isspace():
                s0 += 1
        lead = ""
        if s1 - s0 < SHORT and k > 0 and spans[k - 1][1] - spans[k - 1][0] <= LONG:
            lead = text[spans[k - 1][0]:spans[k - 1][1]].strip()
        out.append(Use(f"c{chapter}.b{block}.{s0}", chapter, lead, text[s0:m.start()], m.group(0),
                       text[m.end():s1].rstrip()))
    return out


def _all(book, word: str, max_depth: int) -> list[Use]:
    pat = pattern(word)
    found = []
    for n, ch in enumerate(book.chapters(max_depth)):
        for b, block in enumerate(ch.blocks):
            if pat.search(block.text):
                found += _block_uses(block.text, n, b, pat, book.lang or "en")
    return found


def _order(u: Use) -> tuple[int, ...]:
    return tuple(int(g) for g in _ID.fullmatch(u.id).groups())


def uses(book, word: str, limit: int = 3, max_depth: int = 2) -> tuple[list[Use], int]:
    """Up to ``limit`` passages of the book with the word, in book order, and how many sentences say it. The picks
    prefer a passage of about AIM characters with the word inside it, then a chapter or an ending not picked yet."""
    found = _all(book, word, max_depth)
    ranked = sorted(found, key=lambda u: abs(len(u.text) - AIM) / AIM + (0.5 if not u.before.strip() else 0))
    picked: list[Use] = []
    while len(picked) < min(limit, len(ranked)):
        chapters = {p.chapter for p in picked}
        forms = {p.word.lower() for p in picked}
        rest = [u for u in ranked if all(u is not p for p in picked)]
        picked.append(next((u for u in rest if u.chapter not in chapters or u.word.lower() not in forms), rest[0]))
    return sorted(picked, key=_order), len(found)


SAY_IT = "say"  # the id of the short sentence built to say the word in, when the book has none the entry applies to


def say_it(word: str) -> str:
    return f"Say it: {word.strip().rstrip('*')}."


def _takes_entry(form: str, word: str) -> bool:
    """Whether a saved entry for ``word`` changes this form of it: the word itself and its 's, not a plural."""
    if word.strip().endswith("*"):  # a wildcard entry changes the word with any ending
        return True
    w = word.strip().lower()
    return form.lower().replace("’", "'") in (w, w + "'s")


def choose_in(book, word: str, picked: list[Use], max_depth: int = 2) -> str:
    """The sentence the choices of "Which sounds right?" play in: the first picked one whose form of the word the saved
    entry applies to, else the best such sentence of the book, else SAY_IT (a short built one)."""
    hit = next((u for u in picked if _takes_entry(u.word, word)), None)
    if hit is None:
        found = [u for u in _all(book, word, max_depth) if _takes_entry(u.word, word)]
        hit = min(found, key=lambda u: abs(len(u.text) - AIM) / AIM, default=None)
    return hit.id if hit else SAY_IT


def use_by_id(book, word: str, use_id: str, max_depth: int = 2) -> Use | None:
    """The passage an id names, when it is still in the book and says the word; None otherwise."""
    m = _ID.fullmatch(use_id or "")
    if not m:
        return None
    n, b, _ = (int(g) for g in m.groups())
    chapters = book.chapters(max_depth)
    if not (0 <= n < len(chapters) and 0 <= b < len(chapters[n].blocks)):
        return None
    found = _block_uses(chapters[n].blocks[b].text, n, b, pattern(word), book.lang or "en")
    return next((u for u in found if u.id == use_id), None)
