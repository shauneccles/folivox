"""Bracketed book text, the way a narrator reads it (owner decisions, 2026-12-01 and 2026-12-04).

A bracketed note about the printed page (an illustration, figure, plate or footnote) is not read; a footnote number
(``[12]``, ``{3}``) is not read. A stage direction typed into the book (``[whispering]``, ``[soft tone]``,
``[pause]``) is never read aloud either: the planner gives it to the reader as a tag in that reader's own spelling, or
leaves it out (folivox.tts.tags), and this normaliser drops any it meets elsewhere (a poem, a heading). Any other
bracketed text is read without its brackets (``[sic]`` becomes "sic", ``[the king]`` "the king").

A direction is one to four words of letters, each word perhaps hyphenated (``[long-break]``), and nothing else: no
digits, commas or colons. Words that look like an editor's rather than a direction stay book text: ``[sic]``,
``[ibid]``, a single letter (``[a]``), words that start with an article or a pronoun (``[the king]``, ``[his]``)
and a name in capitals after the first word (``[Mr Smith]``); a tag any reader knows (``[a pause]``) is a direction
all the same.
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
EDITORIAL = frozenset({"sic", "ibid", "et al", "etc"})
# an interpolation of the editor's starts with one of these ("[the king]"); a direction does not
_EDITOR_START = frozenset({"the", "a", "an", "this", "that", "these", "those", "he", "she", "it", "they", "we", "i",
                           "you", "him", "her", "them", "us", "me", "his", "its", "their", "our", "my", "your"})


class Direction(NamedTuple):
    start: int  # of the opening bracket in the text
    end: int  # after the closing bracket
    tag: str  # the words, as a tag (folivox.markup.norm_tag)


def direction(inner: str) -> str:
    """``inner`` (the words between a pair of brackets) as a tag when it is a stage direction, else ""."""
    from folivox.markup import norm_tag

    words = inner.split()
    if not _WORDS.fullmatch(" ".join(words)) or _PAGE.match(words[0]):
        return ""
    tag = norm_tag(inner)
    if len(tag) < 2:
        return ""
    from folivox.tts.tags import known

    if known(tag):
        return tag
    if tag in EDITORIAL or tag.split()[0] in _EDITOR_START:
        return ""
    if any(w[:1].isupper() and not w.isupper() for w in words[1:]):  # a name: "[Mr Smith]", "[New York]"
        return ""
    return tag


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
