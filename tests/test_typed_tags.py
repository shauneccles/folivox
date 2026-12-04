"""Stage directions typed into a book's own text, such as "[whispering]" (the owner's Drama 3 book, 2026-12-04).

A bracket whose words are a known tag (or a close variant of one) is a direction: each reader gets it in its own
spelling, or not at all, by the same rule as a markup tag (folivox.tts.tags), and quality control never expects to hear
it. Any other bracket is book text, read as words on every reader (owner decision 2026-12-04, review H1).
"""
from __future__ import annotations

import re

import pytest

from folivox import markup as mk
from folivox.book import Block, BlockKind, Chapter
from folivox.markup import known_tags, tag_database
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


@pytest.mark.parametrize("engine", READERS)
def test_tags_turned_off_in_the_books_markup_leave_typed_directions_out(engine):
    opts = RenderOptions(output=None, tts=engine, lang="en", qa=False)
    off = mk.Markup(expression_tags=False)
    chunks = plan_chapter(Chapter("", [Block(BlockKind.PARAGRAPH, OWNER)]), chunk_options(opts, None, "en"),
                          tag_context(off, 0, opts))
    assert " ".join(c.text for c in chunks) == PLAIN


def test_a_known_direction_on_its_own_line_or_in_a_poem_is_not_read():
    ch = Chapter("", [Block(BlockKind.PARAGRAPH, "[pause]"),
                      Block(BlockKind.POEM, "[whispering]\nThe owl and the pussycat")])
    for engine in READERS:
        opts = ChunkOptions(lang="en", speak_headings=False, engine=engine)
        assert [c.text for c in plan_chapter(ch, opts)] == ["The owl and the pussycat."], engine


@pytest.mark.parametrize("typed,given,heard", [
    ("She left the room [laughs].", "She left the room. [laughs]", "She left the room."),
    ("She left the room. [sighs]", "She left the room. [sighs]", "She left the room."),
    ('"Come here," [whispering] she said.', '"Come here," [whisper] she said.', '"Come here," she said.'),
    ("\u2014 [whispering] Go away.", "[whisper] Go away.", "Go away."),
    # before a comma it stays with the word before it, not with the next clause (review, minor)
    ("Hello [laughs], he said.", "Hello [laughs], he said.", "Hello, he said."),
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
    # no Fish build fits a test box: name one
    builds = {"fish-drama3": "drama3-native-q3", "fish-s2": "s2pro-native-q8", "voxcpm2": "auto"}
    for engine, tags_on in (("fish-drama3", True), ("fish-s2", True), ("fish-s2", False), ("voxcpm2", True)):
        ev, j = Rec(), Journal(tmp_path / f"{engine}-{tags_on}")
        plan_book(book, RenderOptions(output=tmp_path / "x.m4b", tts=engine, tts_build=builds[engine], lang="en",
                                      qa=False, expression_tags=tags_on), j, "v", ev)
        j.close()
        seen[engine, tags_on] = ev.warnings
    drama = seen["fish-drama3", True]
    assert "fish-drama3 does not use these expression tags, so they are left out: soft tone" in drama
    assert not any("expression tags" in w.lower() for w in seen["fish-s2", True])
    assert ("Expression tags are off, so the directions written in the book are left out, not read: pause, soft tone, "
            "whispering") in seen["fish-s2", False]
    # a reader with no tags names the directions it leaves out too (review M3)
    assert ("Expression tags are not used with this engine; it reads the text without them, so these are left "
            "out: pause, soft tone, whispering") in seen["voxcpm2", True]


def test_drama3_is_given_its_own_spelling_or_nothing():
    assert tags.render("fish-drama3", "whispering") == "[whisper]"
    assert tags.render("fish-drama3", "whispered") == "[whisper]"
    assert tags.render("fish-drama3", "in a whisper") == "[whisper]"
    assert tags.render("fish-drama3", "short pause") == "[pause]"
    assert tags.render("fish-drama3", "laughing") == "[laughs]"
    assert tags.render("fish-drama3", "sighed") == "[sighs]"
    # the tags the database marks for Drama 3 (its card and audio.cpp's docs, and the 2026-12-01 listening test), not
    # Fish S2's other tags until a listening test adds them (owner decision 2026-12-04)
    assert tags.render("fish-drama3", "soft tone") == ""
    assert tags.render("fish-drama3", "excited") == ""
    own = {t for g in tags.vocabulary("fish-drama3")["groups"] for t in g["tags"]}
    assert own == {"whisper", "pause", "sighs", "laughs"} == known_tags("drama3")


def test_each_readers_list_says_where_it_came_from():
    readers = tag_database()["readers"]
    # CosyVoice 3's tags are tokens of the model; Folivox gives it four of them (owner decision)
    tokens = set(readers["cosyvoice3"]["tokenizer_tags"])
    assert {"[laughter]", "[sigh]", "[breath]", "<strong>", "</strong>"} <= tokens
    for word in ("laugh", "sigh", "breath", "stress"):
        given = tags.render("cosyvoice3", word)
        assert given in tokens, (word, given)
    # Fish models have no text tags in their tokenizers: Drama 3's list comes from its card, docs and listening
    assert readers["fish-drama3"]["tokenizer_tags"] == [] and readers["fish-s2"]["tokenizer_tags"] == []
    assert readers["fish-drama3"]["tags"] == {"laughs": ["audiocpp-d3", "d3card"], "pause": ["listen-2026-12-01"],
                                              "sighs": ["audiocpp-d3", "d3card"], "whisper": ["listen-2026-12-01"]}
    ids = {s["id"] for s in tag_database()["sources"]}
    assert all(set(v) <= ids for r in ("fish-drama3", "fish-s2") for v in readers[r]["tags"].values())


@pytest.mark.parametrize("typed,tag", [("[whispering]", "whispering"), ("[Soft Tone]", "soft tone"),
                                       ("[long-break]", "long-break"), ("[LAUGHS]", "laughs"),
                                       ("[whispers]", "whispers"), ("[sighed]", "sighed"), ("[a beat]", "a beat"),
                                       ("[in a whisper]", "in a whisper"), ("[excited]", "excited")])
def test_a_known_tag_or_a_close_variant_in_brackets_is_a_direction(typed, tag):
    assert [d.tag for d in directions(f"She said {typed} hello.")] == [tag]


# The review's lost-word cases (2026-12-04, H1): on 95c8527 each of these lost its words; they are book text.
LOST = [
    ("He went to [Paris].", "He went to Paris."),
    ("He [Holmes] said it was over.", "He Holmes said it was over."),
    ("[To be continued]", "To be continued"),
    ("[continued]", "Continued"),
    ("[END]", "END"),
    ("[Greek text]", "Greek text"),
    ("[Applause]", "Applause"),
    ("[Signed] John Smith.", "Signed John Smith."),
    ("[NASA] launched it.", "NASA launched it."),
    ("[Aside] I know it.", "Aside I know it."),
    ("[Exit]", "Exit"),
    ("[Dies]", "Dies"),
    ("[Within] Who calls?", "Within Who calls?"),
    ("The [old] king died.", "The old king died."),
    ("Bonjour [good morning], he said.", "Bonjour good morning, he said."),
    ("[softly] Come in.", "softly Come in."),
    ("He paused [sic] and went on.", "He paused sic and went on."),
    ("The [the king] left.", "The the king left."),
]
LOST_RU = [
    ("Он [Иван] сказал это.", "Иван"),
    ("Она [его мать] ушла.", "его мать"),
    ("[нрзб] слово.", "нрзб"),
]


@pytest.mark.parametrize("engine", READERS)
@pytest.mark.parametrize("typed,read", LOST)
def test_a_bracket_that_is_not_a_known_tag_is_read_as_words_on_every_reader(engine, typed, read):
    for markup in (False, True):
        chunks = plan(engine, typed, markup)
        text = " ".join(c.text for c in chunks)
        heard = " ".join(c.source for c in chunks)
        assert heard.lower().split() == read.lower().split(), (engine, markup, heard)  # QA expects every word
        assert "[" not in text and text.lower().split() == read.lower().split(), (engine, markup, text)


@pytest.mark.parametrize("engine", READERS)
@pytest.mark.parametrize("typed,words", LOST_RU)
def test_a_russian_insertion_is_read_as_words(engine, typed, words):
    opts = RenderOptions(output=None, tts=engine, lang="ru", qa=False, stress="none")
    chunks = plan_chapter(Chapter("", [Block(BlockKind.PARAGRAPH, typed)]), chunk_options(opts, None, "ru"), None)
    text = " ".join(c.text for c in chunks).lower()
    assert "[" not in text and all(w in text for w in words.lower().split()), (engine, text)
    assert all(w in " ".join(c.source for c in chunks).lower() for w in words.lower().split())


@pytest.mark.parametrize("typed", ["[1]", "[12]", "[sic]", "[Illustration: The White Rabbit]", "[Illustration]",
                                   "[the king]", "[Mr Smith]", "[...]", "[a]", "[Paris]", "[old]", "[softly]",
                                   "[speaking slowly, half asleep]", "[one two three four five]", "[Иван]"])
def test_other_brackets_are_not_directions(typed):
    assert directions(f"He said {typed} it.") == []


def test_editorial_brackets_keep_their_earlier_rules():
    out = brackets("He paused [sic] and went on [1]. [Illustration: a rabbit] The king [the father] left [whispering].")
    assert out == "He paused sic and went on . The king the father left."
