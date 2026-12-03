"""Stage directions typed into a book's own text, such as "[whispering]" (the owner's Drama 3 book, 2026-12-04).

Each reader gets a typed direction in its own spelling, or not at all, by the same rule as a markup tag
(folivox.tts.tags): nothing in brackets is read aloud, and quality control never expects it to be heard.
"""
from __future__ import annotations

import re

import pytest

from folivox import markup as mk
from folivox.book import Block, BlockKind, Chapter
from folivox.pipeline import RenderOptions, chunk_options, tag_context
from folivox.text.brackets import brackets, directions
from folivox.text.chunk import ChunkOptions, plan_chapter
from folivox.tts import tags

# The owner's own text (2026-12-04): Drama 3 read "whispering", "soft tone" and "pause" aloud.
OWNER = ("[whispering] And here... creeping through the bedroom undergrowth, [soft tone] our hunter finally spots the "
         "elusive pair of pants. [pause] [whispering] Gently now... one sudden move, and they'll bolt straight back "
         "into the laundry.")
PLAIN = ("And here… creeping through the bedroom undergrowth, our hunter finally spots the elusive pair of pants. "
         "Gently now… one sudden move, and they'll bolt straight back into the laundry.")
EXPECTED = {
    "fish-drama3": ("[whisper] And here… creeping through the bedroom undergrowth, our hunter finally spots the "
                    "elusive pair of pants. [pause] [whisper] Gently now… one sudden move, and they'll bolt straight "
                    "back into the laundry."),
    "fish-s2": ("[whispering] And here… creeping through the bedroom undergrowth, [soft tone] our hunter finally "
                "spots the elusive pair of pants. [pause] [whispering] Gently now… one sudden move, and they'll bolt "
                "straight back into the laundry."),
    "cosyvoice3": PLAIN,
    "voxcpm2": PLAIN,
}
READERS = tuple(EXPECTED)


def plan(engine: str, text: str, markup: bool, **over):
    opts = RenderOptions(output=None, tts=engine, lang="en", qa=False, **over)
    ctx = tag_context(mk.Markup(), 0, opts) if markup else None
    return plan_chapter(Chapter("", [Block(BlockKind.PARAGRAPH, text)]), chunk_options(opts, None, "en"), ctx)


def own_spellings(engine: str) -> set[str]:
    """The bracketed words this reader may be given: its list, or any words on Fish S2."""
    return {f"[{t}]" for g in tags.vocabulary(engine)["groups"] for t in g["tags"]}


@pytest.mark.parametrize("markup", [False, True], ids=["no markup", "with markup"])
@pytest.mark.parametrize("engine", READERS)
def test_the_owners_text_gives_each_reader_its_own_tags_and_reads_none_aloud(engine, markup):
    chunks = plan(engine, OWNER, markup)
    text = " ".join(c.text for c in chunks)
    assert text == EXPECTED[engine]
    outside = re.sub(r"\[[^\]]*\]", "", text).lower()
    assert not re.search(r"\b(whispering|soft tone|pause)\b", outside), outside  # no direction read as words
    if engine != "fish-s2":  # Fish S2 takes any words as a direction
        assert set(re.findall(r"\[[^\]]*\]", text)) <= own_spellings(engine)


@pytest.mark.parametrize("engine", READERS)
def test_quality_control_never_expects_a_direction_to_be_heard(engine):
    chunks = plan(engine, OWNER, markup=True)
    assert " ".join(c.source for c in chunks) == PLAIN


@pytest.mark.parametrize("engine", READERS)
def test_tags_turned_off_leave_typed_directions_out_rather_than_read_them(engine):
    chunks = plan(engine, OWNER, markup=True, expression_tags=False)
    assert " ".join(c.text for c in chunks) == PLAIN


def test_a_direction_on_its_own_line_or_in_a_poem_is_not_read():
    ch = Chapter("", [Block(BlockKind.PARAGRAPH, "[pause]"),
                      Block(BlockKind.POEM, "[softly]\nThe owl and the pussycat")])
    opts = ChunkOptions(lang="en", speak_headings=False, engine="cosyvoice3")
    assert [c.text for c in plan_chapter(ch, opts)] == ["The owl and the pussycat."]


@pytest.mark.parametrize("typed,given,heard", [
    ("She left the room [laughs].", "She left the room. [laughs]", "She left the room."),
    ("She left the room. [sighs]", "She left the room. [sighs]", "She left the room."),
    ('"Come here," [whispering] she said.', '"Come here," [whisper] she said.', '"Come here," she said.'),
    ("\u2014 [whispering] Go away.", "[whisper] Go away.", "Go away."),
])
def test_a_direction_goes_before_its_word_or_after_the_sentence_it_ends(typed, given, heard):
    ch = Chapter("", [Block(BlockKind.PARAGRAPH, typed)])
    chunks = plan_chapter(ch, ChunkOptions(lang="en", speak_headings=False, local_engine=False, engine="fish-drama3"))
    assert [(c.text, c.source) for c in chunks] == [(given, heard)]


def test_a_render_says_which_typed_directions_its_reader_leaves_out(tmp_path):
    from folivox.book import Book, Section
    from folivox.journal import Journal
    from folivox.pipeline import Events
    from folivox.pipeline import plan as plan_book

    class Rec(Events):
        def __init__(self):
            self.warnings = []

        def warning(self, message):
            self.warnings.append(message)

    book = Book(title="T", lang="en", sections=[Section(title="One", blocks=[Block(BlockKind.PARAGRAPH, OWNER)])])
    seen = {}
    for engine, tags_on in (("fish-drama3", True), ("fish-s2", True), ("fish-s2", False)):
        ev, j = Rec(), Journal(tmp_path / f"{engine}-{tags_on}")
        build = {"fish-drama3": "drama3-native-q3", "fish-s2": "s2pro-native-q8"}[engine]  # no build fits a test box
        plan_book(book, RenderOptions(output=tmp_path / "x.m4b", tts=engine, tts_build=build, lang="en", qa=False,
                                      expression_tags=tags_on), j, "v", ev)
        j.close()
        seen[engine, tags_on] = ev.warnings
    drama = seen["fish-drama3", True]
    assert "fish-drama3 does not use these expression tags, so they are left out: soft tone" in drama
    assert not any("expression tags" in w.lower() for w in seen["fish-s2", True])
    assert ("Expression tags are off, so the directions written in the book are left out, not read: pause, soft tone, "
            "whispering") in seen["fish-s2", False]


def test_drama3_is_given_its_own_spelling_or_nothing():
    assert tags.render("fish-drama3", "whispering") == "[whisper]"
    assert tags.render("fish-drama3", "in a whisper") == "[whisper]"
    assert tags.render("fish-drama3", "short pause") == "[pause]"
    assert tags.render("fish-drama3", "laughing") == "[laughs]"
    # Fish S2's tags that Drama 3 has no tag for are left out, not passed on (known_tags() lists all 97)
    assert tags.render("fish-drama3", "soft tone") == ""
    assert tags.render("fish-drama3", "excited") == ""


@pytest.mark.parametrize("typed,tag", [("[whispering]", "whispering"), ("[Soft Tone]", "soft tone"),
                                       ("[long-break]", "long-break"), ("[LAUGHS]", "laughs"),
                                       ("[speaking slowly and sadly]", "speaking slowly and sadly"),
                                       ("[a beat]", "a beat"), ("[шёпотом]", "шёпотом")])
def test_a_short_bracketed_direction_is_recognised(typed, tag):
    assert [d.tag for d in directions(f"She said {typed} hello.")] == [tag]


@pytest.mark.parametrize("typed", ["[1]", "[12]", "[sic]", "[Illustration: The White Rabbit]", "[Illustration]",
                                   "[the king]", "[his]", "[Mr Smith]", "[New York]", "[...]", "[a]",
                                   "[speaking slowly, half asleep]", "[one two three four five]"])
def test_editorial_brackets_are_not_directions(typed):
    assert directions(f"He said {typed} it.") == []


def test_editorial_brackets_keep_their_earlier_rules():
    out = brackets("He paused [sic] and went on [1]. [Illustration: a rabbit] The king [the father] left [softly].")
    assert out == "He paused sic and went on . The king the father left."
