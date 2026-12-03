"""The studio's choice of reader for a guest's book, and what it needs from the book (owner decision 2026-12-03,
folivox-notes docs/superpowers/specs/2026-12-03-reader-choice-design.md).

A guest is never asked to choose a model by name: the studio picks a reader among those the guest may use and that can
read this book in the chosen voice, by the owner's order, and says why in one line. Fish Drama 3 is picked instead for a
book with a lot of dialogue, once the guest has accepted its terms; otherwise it is only offered to compare by ear, on
the line :func:`sample_line` finds in the book.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

DEFAULT_ORDER: tuple[str, ...] = ("voxcpm2", "cosyvoice3", "fish-s2", "fish-drama3")
DRAMA = "fish-drama3"
# the share of a book's letters inside quotation marks from which it counts as dialogue-heavy: the opening of "A Scandal
# in Bohemia" is 0.00, the Aesop bench text 0.22, the model trials' dialogue chapter 0.63
DIALOGUE_SHARE = 0.40
AIM, MIN, MAX = 150, 80, 220  # the comparison line's length: about AIM, whole sentences between MIN and MAX


@dataclass(frozen=True)
class Reader:
    """A reader the person may use, as the studio knows it for this book and voice."""
    name: str
    runs: bool = True  # it can run for this person now (preflight.readiness)
    speaks: bool = True  # it reads the book's language
    voice_ok: bool = True  # the chosen voice works with it
    terms: Literal["none", "accepted", "due"] = "none"  # its licence, for a guest: none to accept, accepted, or due
    paid: bool = False  # an online reader: compared with its cost, never picked (owner decision 2026-12-03)


@dataclass(frozen=True)
class Pick:
    engine: str
    why: Literal["order", "dialogue"]  # the first in the owner's order, or Drama 3 for a book with a lot of dialogue


def ordered(readers: list[Reader], order: Sequence[str]) -> list[Reader]:
    """The readers that pass the filters (they run, read the book, take the voice), in ``order``, then the others in
    the order given; the paid ones after the free."""
    rank = {name: i for i, name in enumerate(order)}
    ok = [r for r in readers if r.runs and r.speaks and r.voice_ok]
    return sorted(ok, key=lambda r: (r.paid, rank.get(r.name, len(rank))))  # stable: the rest keep their order


def pick(readers: list[Reader], order: Sequence[str], dialogue: float) -> Pick | None:
    """The reader the studio picks; None when no free reader passes the filters (a paid one is never picked: the guest
    chooses it, at its cost). Drama 3 for a book whose dialogue share is DIALOGUE_SHARE or more when its terms are not
    due; else the first other reader in the order whose terms are not due; one whose terms are due (Drama 3 last) only
    when nothing else passes (its licence step is then asked for before anything is made, as for any reader)."""
    found = [r for r in ordered(readers, order) if not r.paid]
    drama = next((r for r in found if r.name == DRAMA), None)
    if drama is not None and drama.terms != "due" and dialogue >= DIALOGUE_SHARE:
        return Pick(DRAMA, "dialogue")
    others = [r for r in found if r.name != DRAMA] + ([drama] if drama is not None else [])
    first = next((r for r in others if r.terms != "due"), others[0] if others else None)
    return Pick(first.name, "order") if first is not None else None


# what a reader says as dialogue: “…”, «…», „…“, "…", and ‘…’ opened at a word's start and closed at its end, so an
# apostrophe (don’t, the dog’s) opens nothing
_QUOTED = re.compile(r"\u201c[^\u201d]*\u201d|\u00ab[^\u00bb]*\u00bb|\u201e[^\u201c\u201d]*[\u201c\u201d]|\"[^\"\n]*\"|"
                     r"(?<!\w)\u2018[^\u2018]*?\u2019(?!\w)")
_SPACE = re.compile(r"\s+")


def _blocks(book, max_depth: int):
    for ch in book.chapters(max_depth):
        yield from ch.blocks


def dialogue_share(book, max_depth: int = 2) -> float:
    """The share of the book's characters (spaces left out) inside quotation marks, the marks included."""
    total = inside = 0
    for block in _blocks(book, max_depth):
        total += len(_SPACE.sub("", block.text))
        inside += sum(len(_SPACE.sub("", m.group(0))) for m in _QUOTED.finditer(block.text))
    return inside / total if total else 0.0


_WORD = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*")


def _ordinary(sentence: str) -> bool:
    """A sentence every reader can say the same way: lower-case words, no digits, no capitalised word but its first and
    "I" (a name, which Words to check deals with)."""
    words = _WORD.findall(sentence)
    if not words or re.search(r"\d", sentence) or not any(w.islower() for w in words):
        return False
    return all(not w[0].isupper() or w == "I" or w.startswith("I\u2019") or w.startswith("I'") for w in words[1:])


def _cut(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= AIM:
        return text
    head = text[:AIM + 1]
    return head[:head.rfind(" ")].rstrip(" ,;:") if " " in head else text[:AIM]


def sample_line(book, max_depth: int = 2) -> str:
    """The line the readers are compared on: the first run of whole ordinary sentences in one paragraph that is MIN to
    MAX characters long, built up to about AIM; else the first paragraph's first AIM characters, cut at a space; else
    the first block's; "" for a book with no text."""
    from folivox.book import BlockKind
    from folivox.text.chunk import sentences

    lang = book.lang or "en"
    blocks = list(_blocks(book, max_depth))
    paragraphs = [b for b in blocks if b.kind == BlockKind.PARAGRAPH and b.text.strip()]
    for block in paragraphs:
        said = [" ".join(s.split()) for s in sentences(block.text, lang) if s.strip()]
        for i in range(len(said)):
            line = ""
            for s in said[i:]:
                if not _ordinary(s):
                    break
                longer = f"{line} {s}".strip()
                if len(longer) > MAX or (len(line) >= MIN and abs(len(longer) - AIM) >= abs(len(line) - AIM)):
                    break
                line = longer
            if len(line) >= MIN:
                return line
    first = next(iter(paragraphs), None) or next((b for b in blocks if b.text.strip()), None)
    return _cut(first.text) if first is not None else ""
