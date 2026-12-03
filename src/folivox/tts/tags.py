"""What each engine is given for an expression tag.

Design: docs/superpowers/specs/2026-12-01-expressive-tags-design.md.

Measured on audio.cpp v0.9.4 (2026-12-01): Fish S2 acts on any bracketed direction and never read a whole one aloud;
Drama 3 acts strongly on its own ``[laughs]`` and ``[sighs]`` and on the short documented tags; CosyVoice 3 reads aloud
every tag that is not one of its tokens. So a tag is written in the engine's own spelling, or not at all: nothing that
would be read aloud reaches an engine. Owner decision: CosyVoice 3 gets only laughter, sigh, breath and emphasis.

Drama 3 gets its own list and nothing else: the tags its upstream documents (``[laughs]``, ``[sighs]``; audio.cpp
docs/models/fish_drama3.md) and the two measured to work on it (``[whisper]``, ``[pause]``; design 5.2), each from its
synonyms (``[whispering]`` is given as ``[whisper]``). Fish S2's other tags are left out on Drama 3 (2026-12-04: it
used to pass every tag of the database, Fish S2's 95 included).

The same rule covers a direction typed into the book's own text (folivox.text.brackets).
"""
from __future__ import annotations

from folivox.markup import known_tags, norm_tag

STRONG = "<strong>"  # CosyVoice 3's emphasis: the planner wraps the next word in <strong>…</strong>

LAUGH = frozenset({"laugh", "laughs", "laughing", "laughter", "chuckle", "chuckles", "chuckling", "giggle", "giggles",
                   "giggling"})
SIGH = frozenset({"sigh", "sighs", "sighing"})
BREATH = frozenset({"breath", "breathe", "breathing", "inhale", "inhales", "exhale", "exhales", "deep breath"})
EMPHASIS = frozenset({"emphasis", "emphasise", "emphasize", "stress", "stressed"})
WHISPER = frozenset({"whisper", "whispers", "whispering", "whispered", "in a whisper", "whispering softly",
                     "soft whisper"})
PAUSE = frozenset({"pause", "pauses", "pausing", "paused", "a pause", "short pause", "long pause", "break",
                   "long-break", "long break", "beat", "a beat"})

FISH_FREE = ("fish-s2", "fish")  # Fish S2 and Fish Audio online: any direction, free-form included


def _cosyvoice3(tag: str) -> str:
    if tag in LAUGH:
        return "[laughter]"
    if tag in SIGH:
        return "[sigh]"
    if tag in BREATH:
        return "[breath]"
    if tag in EMPHASIS:
        return STRONG
    return ""


_SAID_AS = {"whisper": WHISPER, "pause": PAUSE, "sighs": SIGH, "laughs": LAUGH}  # a reader's tag: the words it means


def _drama3(tag: str) -> str:
    """Drama 3's own tag for ``tag`` (its list in :data:`_VOCABULARY`), or "" (left out)."""
    own = (t for _, group in _VOCABULARY["fish-drama3"] for t in group)
    return next((f"[{t}]" for t in own if tag == t or tag in _SAID_AS.get(t, ())), "")


def render(engine: str, tag: str) -> str:
    """The text ``engine`` is given for ``tag``: ``[tag]`` in its spelling, :data:`STRONG`, or "" (dropped)."""
    tag = norm_tag(tag)
    if not tag:
        return ""
    if engine in FISH_FREE:
        return f"[{tag}]"
    if engine == "fish-drama3":
        return _drama3(tag)
    if engine == "cosyvoice3":
        return _cosyvoice3(tag)
    return ""


def takes_any(engine: str) -> bool:
    """Whether the engine acts on any expression tag at all (cloud engines other than Fish read the text plain)."""
    return engine in (*FISH_FREE, "fish-drama3", "cosyvoice3")


# Each reader's own list, as Add a tag offers it (Wave 2, owner decision Q5): "said" (how a line is said) and "sounds".
_VOCABULARY: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    "fish-s2": [("said", ("whisper", "excited", "shouting", "sad")), ("sounds", ("sigh", "laughing", "chuckle"))],
    "fish-drama3": [("said", ("whisper", "pause")), ("sounds", ("sighs", "laughs"))],
    "cosyvoice3": [("sounds", ("laugh", "sigh", "breath", "stress"))],
}


def vocabulary(engine: str) -> dict:
    """The tags ``engine`` acts on, grouped as Add a tag shows them, and whether it also takes free words (Fish S2
    and Fish online only): ``{"groups": [{"name": "said" | "sounds", "tags": [...]}], "free": bool}``."""
    key = "fish-s2" if engine in FISH_FREE else engine
    groups = [{"name": name, "tags": list(tags)} for name, tags in _VOCABULARY.get(key, [])]
    return {"groups": groups, "free": engine in FISH_FREE}


def takes(engine: str, tag: str) -> bool:
    """Whether a person may put ``tag`` in for ``engine``: any words on Fish S2 and Fish online, else a tag the
    reader acts on (its list, or a word it reads the same way, such as "deep breath" for CosyVoice 3)."""
    return engine in FISH_FREE or bool(render(engine, tag))


def dropped(engine: str, used: set[str]) -> set[str]:
    """The tags of ``used`` that ``engine`` does not take."""
    return {t for t in used if not render(engine, t)}


def known(tag: str) -> bool:
    """Whether some reader has a tag for ``tag`` (a normalised tag): the tag database or a reader's own words."""
    tag = norm_tag(tag)
    return tag in known_tags() or any(tag in words for words in (LAUGH, SIGH, BREATH, EMPHASIS, WHISPER, PAUSE))
