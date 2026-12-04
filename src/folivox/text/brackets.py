"""Bracketed book text, the way a narrator reads it (owner decisions, 2026-12-01 and 2026-12-04).

A bracketed note about the printed page (an illustration, figure, plate or footnote) is not read; a footnote number
(``[12]``, ``{3}``) is not read. A stage direction typed into the book (``[whispering]``, ``[soft tone]``,
``[pause]``) is never read aloud either: the planner gives it to the reader as a tag in that reader's own spelling, or
leaves it out (folivox.tts.tags), and this normaliser drops any it meets elsewhere (a poem, a heading). Any other
bracketed text is read without its brackets, on every reader (``[sic]`` becomes "sic", ``[Paris]`` "Paris").

Owner ruling 2026-12-04 (after review H1 and the re-review): a bracket is a direction only when it is written all in
lowercase and its whole content is exactly a known tag (folivox.tts.tags.known: the tag database's tags, the synonyms
listed in tags.py and the readers' own tags). No stemming, no prefixes, no fuzzy matching: ``[whispering]``,
``[soft tone]`` and ``[pause]`` are directions; ``[pants]``, ``[scar]`` and ``[move]`` are words, and so are
``[Pause]``, ``[Happy]`` and ``[Echo]`` with their capitals (a name, a heading). So a bracket alone on a line or
in a heading is read too, unless it is a lowercase exact tag. Anything else stays book text, so a name, an editor's
insertion or a word in another language is never lost: a word read aloud can be heard and fixed, a word silently left
out can't. The tags are English, so a Russian direction such as ``[шёпотом]`` is read as words.

A paired tag typed around words (``<whisper>Gently now</whisper>``) is a direction too when it is all lowercase,
its name is one Fish documents for Drama 3 (folivox.tts.tags.PAIRED) and it is closed: the tags are left out and
the words read (controller ruling 2026-12-04). Anything else in angle brackets is read as text.
"""
from __future__ import annotations

import re
from typing import NamedTuple

NOTE = re.compile(r"\[\s*(?:illustrations?|figures?|fig\.|plates?|footnotes?)\b[^\[\]]*\]\s*", re.IGNORECASE)
NUMBER = re.compile(r"\[\d+\]|\{\d+\}")
OTHER = re.compile(r"\[([^\[\]]*)\]")


class Direction(NamedTuple):
    start: int  # of the opening bracket in the text
    end: int  # after the closing bracket
    tag: str  # the words, as a tag (folivox.markup.norm_tag)


def direction(inner: str) -> str:
    """``inner`` (the words between a pair of brackets) as a tag when it is a stage direction, else ""."""
    from folivox.markup import norm_tag
    from folivox.tts.tags import known

    tag = norm_tag(inner)
    return tag if tag and inner == inner.lower() and known(tag) else ""


# one tag of a pair: "<whisper>" or "</whisper>", a lowercase name
PAIR_TAG = re.compile(r"<(/?)([a-z]+)>")


class Paired(NamedTuple):
    start: int  # of the opening tag
    inner: int  # where its words start (after the opening tag)
    close: int  # where the closing tag starts
    end: int  # after the closing tag
    tag: str  # as a tag list shows it: "<whisper>…</whisper>"


def paired(text: str) -> list[Paired]:
    """The paired tags typed into ``text``, nested ones included, in the order they open. A pair is closed by the
    same name and holds words; an opening tag never closed, or a closing tag with no opening, is not one."""
    if "</" not in text:
        return []
    from folivox.tts.tags import PAIRED as NAMES
    from folivox.tts.tags import paired as shown

    out, open_ = [], []  # open_: (name, start, inner) of the tags still open
    for m in PAIR_TAG.finditer(text):
        closing, name = m.group(1), m.group(2)
        if name not in NAMES:
            continue
        if not closing:
            open_.append((name, m.start(), m.end()))
            continue
        k = next((k for k in range(len(open_) - 1, -1, -1) if open_[k][0] == name), None)
        if k is None:
            continue
        _, start, inner = open_[k]
        del open_[k:]  # a tag opened inside it and never closed is not a pair
        if PAIR_TAG.sub("", text[inner:m.start()]).strip():
            out.append(Paired(start, inner, m.start(), m.end(), shown(name)))
    return sorted(out)


def pair_tags(found: list[Paired]) -> list[tuple[int, int]]:
    """Where the two tags of each pair stand in the text, (start, end), in order."""
    return sorted(c for p in found for c in ((p.start, p.inner), (p.close, p.end)))


def drop_paired(text: str) -> str:
    """``text`` with its paired tags taken off and their words kept (nested ones too)."""
    for a, e in reversed(pair_tags(paired(text))):
        text = text[:a] + text[e:]
    return text


def directions(text: str) -> list[Direction]:
    """The stage directions typed into ``text``, in order."""
    if "[" not in text:
        return []
    return [Direction(m.start(), m.end(), tag) for m in OTHER.finditer(text) if (tag := direction(m.group(1)))]


def drop_directions(text: str) -> str:
    """``text`` without its stage directions (and the spaces before each)."""
    for d in reversed(directions(text)):
        a = d.start
        while a > 0 and text[a - 1] in " \t":
            a -= 1
        text = text[:a] + text[d.end:]
    return text


def brackets(text: str) -> str:
    text = NOTE.sub("", text)
    text = NUMBER.sub("", text)
    text = drop_directions(text)  # a direction that reached the normaliser is left out, never read
    text = drop_paired(text)  # a paired tag too; its words are read
    return OTHER.sub(lambda m: m.group(1).strip(), text)
