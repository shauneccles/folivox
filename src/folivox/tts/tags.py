"""What each engine is given for an expression tag.

Design: docs/superpowers/specs/2026-12-01-expressive-tags-design.md.

Measured on audio.cpp v0.9.4 (2026-12-01): Fish S2 acts on any bracketed direction and never read a whole one aloud;
Drama 3 acts strongly on its own ``[laughs]`` and ``[sighs]`` and on the short tags measured on it; CosyVoice 3 reads
aloud every tag that is not one of its tokens. So a tag is written in the engine's own spelling, or not at all: nothing
that would be read aloud reaches an engine. Owner decision: CosyVoice 3 gets only laughter, sigh, breath and emphasis.

Each reader's own list comes from the tag database (expression_tags.json), and the database's "readers" section says
where each list came from: the model's tokenizer (CosyVoice 3's tokens, in audio.cpp's tokenizer code), the model's
card and docs (Drama 3's ``[sighs]`` and ``[laughs]``), or a listening test (Drama 3's ``[whisper]`` and
``[pause]``). tools/reader_tags.py rebuilds it from the GGUFs. Drama 3 gets the tags the database marks for it
("drama3"), each from its synonyms and close variants (``[whispering]`` is given as ``[whisper]``); Fish S2's other
tags are left out on Drama 3 until a listening test adds them (owner decision 2026-12-04).

The same rule covers a direction typed into the book's own text (folivox.text.brackets).
"""
from __future__ import annotations

from functools import lru_cache

from folivox.markup import known_tags, norm_tag, tag_database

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


def _stem(phrase: str) -> str:
    """``phrase`` with each word's ending taken off, so close variants meet: whispers, whispered, whispering →
    whisper; paused, pausing → paus."""
    def word(w: str) -> str:
        for end in ("ing", "ed", "es", "s", "ly"):
            if w.endswith(end) and len(w) - len(end) >= 3:
                w = w[: -len(end)]
                break
        return w[:-1] if w.endswith("e") and len(w) > 3 else w

    return " ".join(word(w) for w in phrase.split())


def _means(tag: str, words) -> bool:
    """Whether ``tag`` is one of ``words`` or a close variant of one."""
    return tag in words or _stem(tag) in {_stem(w) for w in words}


def _cosyvoice3(tag: str) -> str:
    if _means(tag, LAUGH):
        return "[laughter]"
    if _means(tag, SIGH):
        return "[sigh]"
    if _means(tag, BREATH):
        return "[breath]"
    if _means(tag, EMPHASIS):
        return STRONG
    return ""


_SAID_AS = {"whisper": WHISPER, "pause": PAUSE, "sighs": SIGH, "laughs": LAUGH}  # a reader's tag: the words it means


def _drama3(tag: str) -> str:
    """Drama 3's own tag for ``tag`` (a tag the database marks "drama3"), or "" (left out)."""
    own = [t["tag"] for t in tag_database()["tags"] if "drama3" in t["models"]]
    return next((f"[{t}]" for t in own if _means(tag, {t, *_SAID_AS.get(t, ())})), "")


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
# Drama 3's is the database's (the tags marked "drama3"), so a listening test that adds one adds it here too.
_VOCABULARY: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    "fish-s2": [("said", ("whisper", "excited", "shouting", "sad")), ("sounds", ("sigh", "laughing", "chuckle"))],
    "cosyvoice3": [("sounds", ("laugh", "sigh", "breath", "stress"))],
}


def _drama3_groups() -> list[tuple[str, tuple[str, ...]]]:
    own = [t for t in tag_database()["tags"] if "drama3" in t["models"]]
    said = tuple(t["tag"] for t in own if t["category"] != "sound")
    sounds = tuple(t["tag"] for t in own if t["category"] == "sound")
    return [(name, tags) for name, tags in (("said", said), ("sounds", sounds)) if tags]


def vocabulary(engine: str) -> dict:
    """The tags ``engine`` acts on, grouped as Add a tag shows them, and whether it also takes free words (Fish S2
    and Fish online only): ``{"groups": [{"name": "said" | "sounds", "tags": [...]}], "free": bool}``."""
    key = "fish-s2" if engine in FISH_FREE else engine
    listed = _drama3_groups() if key == "fish-drama3" else _VOCABULARY.get(key, [])
    groups = [{"name": name, "tags": list(tags)} for name, tags in listed]
    return {"groups": groups, "free": engine in FISH_FREE}


def takes(engine: str, tag: str) -> bool:
    """Whether a person may put ``tag`` in for ``engine``: any words on Fish S2 and Fish online, else a tag the
    reader acts on (its list, or a word it reads the same way, such as "deep breath" for CosyVoice 3)."""
    return engine in FISH_FREE or bool(render(engine, tag))


def dropped(engine: str, used: set[str]) -> set[str]:
    """The tags of ``used`` that ``engine`` does not take."""
    return {t for t in used if not render(engine, t)}


def known(tag: str) -> bool:
    """Whether ``tag`` is a known tag or a close variant of one (whispering, whispers → whisper): the tag database's
    97 or a reader's own words. Only such words in brackets count as a direction typed into a book."""
    tag = norm_tag(tag)
    return bool(tag) and _stem(tag) in _known_stems()


@lru_cache(maxsize=1)
def _known_stems() -> frozenset[str]:
    words = set(known_tags()).union(LAUGH, SIGH, BREATH, EMPHASIS, WHISPER, PAUSE)
    return frozenset(_stem(w) for w in words)
