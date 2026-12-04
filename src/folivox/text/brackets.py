"""Bracketed book text, the way a narrator reads it (owner decisions, 2026-12-01 and 2026-12-04).

A bracketed note about the printed page (an illustration, figure, plate or footnote) is not read; a footnote number
(``[12]``, ``{3}``) is not read. A stage direction typed into the book (``[whispering]``, ``[soft tone]``,
``[pause]``) is never read aloud either: the planner gives it to the reader as a tag in that reader's own spelling, or
leaves it out (folivox.tts.tags), and this normaliser drops any it meets elsewhere (a poem, a heading). Any other
bracketed text is read without its brackets, on every reader (``[sic]`` becomes "sic", ``[Paris]`` "Paris").

Owner decision 2026-12-04: a bracket is a direction only when its words are a known tag, or a close variant of one
(``whispering``, ``whispers`` → whisper; ``soft tones`` → soft tone): the tag database's 97 and the readers' own
words (folivox.tts.tags.known). One to four words of letters, hyphens allowed. Anything else stays book text, so a
name, an editor's insertion or a word in another language is never lost: a word read aloud can be heard and fixed, a
word silently left out can't.
"""
from __future__ import annotations

import re
from typing import NamedTuple

NOTE = re.compile(r"\[\s*(?:illustrations?|figures?|fig\.|plates?|footnotes?)\b[^\[\]]*\]\s*", re.IGNORECASE)
NUMBER = re.compile(r"\[\d+\]|\{\d+\}")
OTHER = re.compile(r"\[([^\[\]]*)\]")
_WORD = r"[^\W\d_]+(?:-[^\W\d_]+)*"
_WORDS = re.compile(rf"{_WORD}(?:\s+{_WORD}){{0,3}}")
_PAGE = re.compile(r"(?:illustrations?|figures?|fig|plates?|footnotes?)\b", re.IGNORECASE)


class Direction(NamedTuple):
    start: int  # of the opening bracket in the text
    end: int  # after the closing bracket
    tag: str  # the words, as a tag (folivox.markup.norm_tag)


def direction(inner: str) -> str:
    """``inner`` (the words between a pair of brackets) as a tag when it is a stage direction, else ""."""
    from folivox.markup import norm_tag

    words = inner.split()
    if not words or not _WORDS.fullmatch(" ".join(words)) or _PAGE.match(words[0]):
        return ""
    tag = norm_tag(inner)
    from folivox.tts.tags import known

    return tag if known(tag) else ""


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
    return OTHER.sub(lambda m: m.group(1).strip(), text)
