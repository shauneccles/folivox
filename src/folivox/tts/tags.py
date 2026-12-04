"""What each engine is given for an expression tag.

Design: docs/superpowers/specs/2026-12-01-expressive-tags-design.md.

Measured on audio.cpp v0.9.4 (2026-12-01): Fish S2 acts on any bracketed direction and never read a whole one aloud;
CosyVoice 3 reads aloud every tag that is not one of its tokens. So a tag is written in the engine's own spelling, or
not at all: nothing that would be read aloud reaches an engine. Owner decision: CosyVoice 3 gets only laughter, sigh,
breath and emphasis. Drama 3 takes free-form directions as written, like Fish S2 (owner decision 2026-12-04, after a
listening test of 26 tags in which all worked and none was read aloud; Fish's emotion reference: "S3 Pro and Drama 3
accept the same [bracket] cues").

The tag database (expression_tags.json) says in its "readers" section where each reader's tags came from: the model's
tokenizer (CosyVoice 3's tokens, which audio.cpp adds to its tokenizer), the model's card and Fish's docs, or a
listening test. tools/reader_tags.py rebuilds it from the GGUFs.

The same rule covers a direction typed into the book's own text (folivox.text.brackets).
"""
from __future__ import annotations

import re
from functools import lru_cache

from folivox.markup import known_tags, norm_tag, tag_database

STRONG = "<strong>"  # CosyVoice 3's emphasis: the planner wraps the next word in <strong>…</strong>

# Each reader's words and their synonyms, listed in full: a tag matches one exactly or not at all (no stemming, so a
# word such as "pants" or "scar" never meets "panting" or "scared"; owner ruling 2026-12-04, re-review).
LAUGH = frozenset({"laugh", "laughs", "laughing", "laughed", "laughter", "chuckle", "chuckles", "chuckling",
                   "chuckled", "giggle", "giggles", "giggling", "giggled"})
SIGH = frozenset({"sigh", "sighs", "sighing", "sighed"})
BREATH = frozenset({"breath", "breathe", "breathing", "inhale", "inhales", "inhaled", "exhale", "exhales", "exhaled",
                    "deep breath"})
EMPHASIS = frozenset({"emphasis", "emphasise", "emphasize", "stress", "stressed"})
WHISPER = frozenset({"whisper", "whispers", "whispering", "whispered", "in a whisper", "whispering softly",
                     "soft whisper"})
PAUSE = frozenset({"pause", "pauses", "pausing", "paused", "a pause", "short pause", "long pause", "break",
                   "long-break", "long break", "beat", "a beat"})

# Fish S2, Fish Audio online and Drama 3: any direction, free-form included, as written. Drama 3 joined 2026-12-04: the
# owner heard all 26 candidates of a listening test work (none read aloud, some with little effect), and Fish's docs say
# S3 Pro and Drama 3 accept the same bracket cues, "not limited to a fixed set of tags"
FISH_FREE = ("fish-s2", "fish", "fish-drama3")

# Paired tags that change only the words they wrap, as Fish documents them for Drama 3 (https://fish.audio/drama-3/,
# https://docs.fish.audio/api-reference/emotion-reference): typed in a book as ``<whisper>Gently now</whisper>``.
# Drama 3 gets them as written (the owner's paired-tags listening test, 2026-12-04); every other reader leaves them out
# and reads the words.
PAIRED = ("whisper", "emphasis", "soft", "slow", "slower", "faster", "stress", "forceful")
# True: Drama 3 is given paired tags as written (on since the owner's paired-tags listening test, 2026-12-04; False takes
# every reader back to reading the words only). The server's tag_aware
# chunking keeps each "<whisper>" whole but not the pair, so a pair stays whole only in one generation (the windowed
# codec, folivox.tts.native.fish_options); an upstream proposal is in folivox-notes (upstream-issue-text-chunks).
DRAMA3_PAIRED = True
_PAIRED_TAG = re.compile(r"<([a-z]+)>…</\1>")


def paired(name: str) -> str:
    """How a paired tag is written in a tag list: ``<whisper>…</whisper>``."""
    return f"<{name}>…</{name}>"


def paired_parts(tag: str) -> tuple[str, str]:
    """The opening and closing text a paired tag (``<whisper>…</whisper>``) gives, as :func:`render` gave it."""
    a, _, b = tag.partition("…")
    return a, b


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


def render(engine: str, tag: str) -> str:
    """The text ``engine`` is given for ``tag``: ``[tag]`` in its spelling, :data:`STRONG`, or "" (dropped). A paired
    tag (``<whisper>…</whisper>``) is given as written to Drama 3 when :data:`DRAMA3_PAIRED` is on, else dropped."""
    if tag.startswith("<"):
        m = _PAIRED_TAG.fullmatch(tag)
        return tag if m and m.group(1) in PAIRED and DRAMA3_PAIRED and engine == "fish-drama3" else ""
    tag = norm_tag(tag)
    if not tag:
        return ""
    if engine in FISH_FREE:
        return f"[{tag}]"
    if engine == "cosyvoice3":
        return _cosyvoice3(tag)
    return ""


def takes_any(engine: str) -> bool:
    """Whether the engine acts on any expression tag at all (cloud engines other than Fish read the text plain)."""
    return engine in (*FISH_FREE, "cosyvoice3")


# Each reader's own list, as Add a tag offers it (Wave 2, owner decision Q5): "said" (how a line is said) and "sounds".
# Drama 3 and Fish online show Fish S2's (all three take free words).
_VOCABULARY: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    "fish-s2": [("said", ("whisper", "excited", "shouting", "sad")), ("sounds", ("sigh", "laughing", "chuckle"))],
    "cosyvoice3": [("sounds", ("laugh", "sigh", "breath", "stress"))],
}


def vocabulary(engine: str) -> dict:
    """The tags ``engine`` acts on, grouped as Add a tag shows them, and whether it also takes free words (the Fish
    readers): ``{"groups": [{"name": "said" | "sounds", "tags": [...]}], "free": bool}``."""
    key = "fish-s2" if engine in FISH_FREE else engine
    groups = [{"name": name, "tags": list(tags)} for name, tags in _VOCABULARY.get(key, [])]
    return {"groups": groups, "free": engine in FISH_FREE}


def takes(engine: str, tag: str) -> bool:
    """Whether a person may put ``tag`` in for ``engine``: any words on the Fish readers, else a tag the
    reader acts on (its list, or a word it reads the same way, such as "deep breath" for CosyVoice 3)."""
    return engine in FISH_FREE or bool(render(engine, tag))


def dropped(engine: str, used: set[str]) -> set[str]:
    """The tags of ``used`` that ``engine`` does not take."""
    return {t for t in used if not render(engine, t)}


def known(tag: str) -> bool:
    """Whether ``tag`` is exactly a known tag: one of the tag database's, a synonym listed above, or a tag a reader
    has (a CosyVoice 3 token such as ``cough``, a tag on the Fish S2 card such as ``pitch up``). Only such words
    in brackets count as a direction typed into a book (folivox.text.brackets)."""
    return norm_tag(tag) in _known_words()


@lru_cache(maxsize=1)
def _known_words() -> frozenset[str]:
    words = set(known_tags()).union(LAUGH, SIGH, BREATH, EMPHASIS, WHISPER, PAUSE)
    for reader in tag_database().get("readers", {}).values():
        if isinstance(reader, dict):  # its bracketed tokens if the model has any (not <strong>), else its recorded tags
            toks = [x[1:-1] for x in reader.get("tokenizer_tags", []) if x.startswith("[")]
            words.update(toks or reader.get("tags", {}))
    return frozenset(w for w in words if w)
