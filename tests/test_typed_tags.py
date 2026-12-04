"""Stage directions typed into a book's own text, such as "[whispering]" (the owner's Drama 3 book, 2026-12-04).

A bracket written in lowercase whose whole content is exactly a known tag is a direction: each reader gets it in its
own spelling, or not at all, by the same rule as a markup tag (folivox.tts.tags), and quality control never expects to
hear it. Any other bracket is book text, read as words on every reader (owner rulings 2026-12-04: review H1 and the
re-review). Drama 3 takes directions as written, like Fish S2 (owner decision 2026-12-04, after the listening test).
"""
from __future__ import annotations

import re

import pytest

from folivox import markup as mk
from folivox.book import Block, BlockKind, Chapter
from folivox.markup import known_tags, tag_database
from folivox.pipeline import RenderOptions, chunk_options, tag_context
from folivox.text.brackets import brackets, directions, paired
from folivox.text.chunk import ChunkOptions, plan_chapter
from folivox.tts import tags

# The owner's own text (2026-12-04): Drama 3 read "whispering", "soft tone" and "pause" aloud.
OWNER = ("[whispering] And here... creeping through the bedroom undergrowth, [soft tone] our hunter finally spots the "
         "elusive pair of pants. [pause] [whispering] Gently now... one sudden move, and they'll bolt straight back "
         "into the laundry.")
PLAIN = ("And here… creeping through the bedroom undergrowth, our hunter finally spots the elusive pair of pants. "
         "Gently now… one sudden move, and they'll bolt straight back into the laundry.")
AS_WRITTEN = ("[whispering] And here… creeping through the bedroom undergrowth, [soft tone] our hunter finally spots "
              "the elusive pair of pants. [pause] [whispering] Gently now… one sudden move, and they'll bolt straight "
              "back into the laundry.")
EXPECTED = {
    "fish-drama3": AS_WRITTEN,  # owner decision 2026-12-04: Drama 3 takes directions as written, like Fish S2
    "fish-s2": AS_WRITTEN,
    "cosyvoice3": PLAIN,
    "voxcpm2": PLAIN,
}
READERS = tuple(EXPECTED)


def plan(engine: str, text: str, markup: bool, **over):
    opts = RenderOptions(output=None, tts=engine, lang="en", qa=False, **over)
    ctx = tag_context(mk.Markup(), 0, opts) if markup else None
    return plan_chapter(Chapter("", [Block(BlockKind.PARAGRAPH, text)]), chunk_options(opts, None, "en"), ctx)


def own_spellings(engine: str) -> set[str]:
    """The bracketed words this reader may be given: its list, or any words on the Fish readers."""
    return {f"[{t}]" for g in tags.vocabulary(engine)["groups"] for t in g["tags"]}


@pytest.mark.parametrize("markup", [False, True], ids=["no markup", "with markup"])
@pytest.mark.parametrize("engine", READERS)
def test_the_owners_text_gives_each_reader_its_own_tags_and_reads_none_aloud(engine, markup):
    chunks = plan(engine, OWNER, markup)
    text = " ".join(c.text for c in chunks)
    assert text == EXPECTED[engine]
    outside = re.sub(r"\[[^\]]*\]", "", text).lower()
    assert not re.search(r"\b(whispering|soft tone|pause)\b", outside), outside  # no direction read as words
    if not tags.vocabulary(engine)["free"]:  # the Fish readers take any words as a direction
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
    ('"Come here," [whispering] she said.', '"Come here," [whispering] she said.', '"Come here," she said.'),
    ("\u2014 [whispering] Go away.", "[whispering] Go away.", "Go away."),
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
    for engine in ("fish-drama3", "fish-s2"):  # both take every direction as written
        assert not any("expression tags" in w.lower() for w in seen[engine, True]), engine
    assert ("Expression tags are off, so the directions written in the book are left out, not read: pause, soft tone, "
            "whispering") in seen["fish-s2", False]
    # a reader with no tags names the directions it leaves out too (review M3)
    assert ("Expression tags are not used with this engine; it reads the text without them, so these are left "
            "out: pause, soft tone, whispering") in seen["voxcpm2", True]


def test_drama3_is_given_any_direction_as_written_like_fish_s2():
    # owner decision 2026-12-04: all 26 takes of the listening test worked, so no mapping helps (as written,
    # [laughing] and [sighing] worked as well as the card's [laughs] and [sighs])
    for tag in ("whispering", "soft tone", "pause", "laughing", "sighed", "excited", "speaking slowly, half asleep"):
        assert tags.render("fish-drama3", tag) == tags.render("fish-s2", tag) == f"[{tag}]"
    assert tags.vocabulary("fish-drama3") == tags.vocabulary("fish-s2")
    assert tags.vocabulary("fish-drama3")["free"] is True


LISTENED = {"sighs", "laughs", "whisper", "pause", "whispering", "soft tone", "laughing", "chuckling", "sighing",
            "short pause", "break", "excited", "shouting", "sad", "angry", "happy", "surprised", "scared", "sobbing",
            "low voice", "emphasis", "gasping", "clear throat", "inhale", "nervous"}


def test_each_readers_list_says_where_it_came_from():
    db = tag_database()
    readers, sources = db["readers"], {s["id"]: s for s in db["sources"]}
    # CosyVoice 3's tags are tokens of the model; Folivox gives it four of them (owner decision)
    tokens = set(readers["cosyvoice3"]["tokenizer_tags"])
    assert {"[laughter]", "[sigh]", "[breath]", "<strong>", "</strong>"} <= tokens
    for word in ("laugh", "sigh", "breath", "stress"):
        given = tags.render("cosyvoice3", word)
        assert given in tokens, (word, given)
    # Fish models have no text tags in their tokenizers; Drama 3 takes free words on Fish's docs and the owner's
    # listening test (2026-12-04: all 25 tags worked)
    assert readers["fish-drama3"]["tokenizer_tags"] == [] and readers["fish-s2"]["tokenizer_tags"] == []
    d3 = readers["fish-drama3"]
    assert d3["free"] is True and d3["free_sources"] == ["fish-emotion-reference", "fish-drama3-page",
                                                         "listen-2026-12-04"]
    assert sources["fish-emotion-reference"]["url"] == "https://docs.fish.audio/api-reference/emotion-reference"
    assert sources["fish-drama3-page"]["url"] == "https://fish.audio/drama-3/"
    assert "all work" in sources["listen-2026-12-04"]["note"]
    assert {t for t, srcs in d3["tags"].items() if "listen-2026-12-04" in srcs} == LISTENED
    assert LISTENED <= known_tags("drama3")
    # audio.cpp is read at one commit, not main (re-review)
    for sid in ("audiocpp-d3", "cv3-tokenizer"):
        assert re.search(r"/blob/[0-9a-f]{40}/", sources[sid]["url"]), sources[sid]
    assert all(set(v) <= set(sources) for r in ("fish-drama3", "fish-s2") for v in readers[r]["tags"].values())
    assert all(set(r.get("free_sources", [])) <= set(sources) for k, r in readers.items() if k != "note")


@pytest.mark.parametrize("typed,tag", [("[whispering]", "whispering"), ("[soft tone]", "soft tone"),
                                       ("[long-break]", "long-break"), ("[ pause ]", "pause"),
                                       ("[whispers]", "whispers"), ("[sighed]", "sighed"), ("[a beat]", "a beat"),
                                       ("[in a whisper]", "in a whisper"), ("[excited]", "excited"),
                                       # a tag a reader has: a CosyVoice 3 token, a tag on the Fish S2 card
                                       ("[cough]", "cough"), ("[pitch up]", "pitch up")])
def test_a_lowercase_known_tag_in_brackets_is_a_direction(typed, tag):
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
# The re-review's cases (2026-12-04): on 8c4d85e close-variant matching dropped each of these; now a direction must be
# a lowercase exact tag, so each is read (owner ruling 2026-12-04).
REREVIEW = [
    ("She pulled on her [pants] and left.", "She pulled on her pants and left."),  # not "panting"
    ("Simba saw [Scar] at the rock.", "Simba saw Scar at the rock."),  # not "scared"
    ("Sir [Bors] rode on.", "Sir Bors rode on."),  # not "bored"
    ("To [Move] or not.", "To Move or not."),  # not "moved"
    ("The nymph [Echo] answered.", "The nymph Echo answered."),  # a tag, but with a capital
    ("The dog [Happy] barked.", "The dog Happy barked."),
    ("[Pause]", "Pause"),  # alone on a line, with a capital
    ("Intermission [Break]", "Intermission Break"),
    ("[Sighs] and [Whispers] were sold out.", "Sighs and Whispers were sold out."),
    ("[Soft Tone] is a song.", "Soft Tone is a song."),
    ("[LAUGHS]", "LAUGHS"),
    ("The [scar] healed.", "The scar healed."),
    ("Don't [move] it.", "Don't move it."),
]
LOST_RU = [
    ("Он [Иван] сказал это.", "Иван"),
    ("Она [его мать] ушла.", "его мать"),
    ("[нрзб] слово.", "нрзб"),
]


@pytest.mark.parametrize("engine", READERS)
@pytest.mark.parametrize("typed,read", LOST + REREVIEW)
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


@pytest.mark.parametrize("engine", READERS)
@pytest.mark.parametrize("heading", ["[Pause]", "[Break]", "Intermission [Break]", "[Echo]"])
def test_a_bracketed_heading_is_read(engine, heading):
    ch = Chapter(heading, [Block(BlockKind.PARAGRAPH, "It began.")], headings=[heading])
    chunks = plan_chapter(ch, ChunkOptions(lang="en", speak_headings=True, local_engine=False, engine=engine))
    assert chunks[0].kind == "heading", chunks
    want = heading.replace("[", "").replace("]", "").lower().split()
    assert chunks[0].source.lower().strip(".").split() == want and chunks[0].text.lower().strip(".").split() == want


@pytest.mark.parametrize("engine", READERS)
def test_a_tag_a_reader_has_is_never_read_aloud(engine):
    # [cough] is a CosyVoice 3 token and a word Fish acts on; on 8c4d85e it was read as words on every reader
    chunks = plan(engine, "He stopped. [cough] Then he went on.", markup=True)
    text, heard = " ".join(c.text for c in chunks), " ".join(c.source for c in chunks)
    assert heard == "He stopped. Then he went on."
    assert "cough" not in re.sub(r"\[[^\]]*\]", "", text)
    assert ("[cough]" in text) is tags.vocabulary(engine)["free"]


def test_editorial_brackets_keep_their_earlier_rules():
    out = brackets("He paused [sic] and went on [1]. [Illustration: a rabbit] The king [the father] left [whispering].")
    assert out == "He paused sic and went on . The king the father left."


# ---- paired tags typed around words (controller ruling 2026-12-04): "<whisper>Gently now</whisper>" ------------------
# On 1e163d9 they were read aloud as "whisper Gently now /whisper" on every reader. A lowercase, closed paired tag whose
# name Fish documents for Drama 3 is a direction: Drama 3 gets it as written (the owner's paired-tags listening test,
# 2026-12-04), every other reader leaves the tags out and reads the words.
PAIRED_TEXT = ("<whisper>Gently now</whisper>, one sudden move. He said <stress>this</stress> and "
               "<slow>left slowly</slow>.")
PAIRED_WORDS = "Gently now, one sudden move. He said this and left slowly."


@pytest.mark.parametrize("markup", [False, True], ids=["no markup", "with markup"])
@pytest.mark.parametrize("engine", READERS)
def test_drama3_gets_a_paired_tag_as_written_and_the_others_read_its_words(engine, markup):
    chunks = plan(engine, PAIRED_TEXT, markup)
    assert " ".join(c.text for c in chunks) == (PAIRED_TEXT if engine == "fish-drama3" else PAIRED_WORDS)
    assert " ".join(c.source for c in chunks) == PAIRED_WORDS  # QA expects the words only


@pytest.mark.parametrize("engine", READERS)
@pytest.mark.parametrize("name", ["whisper", "emphasis", "soft", "slow", "slower", "faster", "stress", "forceful"])
def test_each_documented_paired_tag_is_a_direction(engine, name):
    assert name in tags.PAIRED
    chunks = plan(engine, f"She said <{name}>hush now</{name}> and went.", markup=True)
    text = f"She said <{name}>hush now</{name}> and went." if engine == "fish-drama3" else "She said hush now and went."
    assert [(c.text, c.source) for c in chunks] == [(text, "She said hush now and went.")]


@pytest.mark.parametrize("engine", READERS)
@pytest.mark.parametrize("typed,read", [
    ("<Whisper>Gently</Whisper> now.", "Whisper Gently /Whisper now."),  # a capital: book text
    ("<whisper>Gently now.", "whisper Gently now."),  # not closed
    ("<shout>Go</shout> now.", "shout Go /shout now."),  # not a documented paired tag
    ("<whisper>Go</slow> now.", "whisper Go /slow now."),  # closed by another name
])
def test_other_angle_brackets_are_read_as_text(engine, typed, read):
    chunks = plan(engine, typed, markup=True)
    assert [(c.text, c.source) for c in chunks] == [(read, read)]


@pytest.mark.parametrize("engine", READERS)
def test_a_paired_tag_in_a_poem_or_a_heading_keeps_its_words(engine):
    poem = Block(BlockKind.POEM, "<whisper>The owl</whisper> and the pussycat")
    ch = Chapter("<emphasis>Part</emphasis> One", [poem], headings=["<emphasis>Part</emphasis> One"])
    chunks = plan_chapter(ch, ChunkOptions(lang="en", speak_headings=True, local_engine=False, engine=engine))
    assert [c.source.rstrip(".") for c in chunks] == ["Part One", "The owl and the pussycat"]
    assert not any("<" in c.text or "emphasis" in c.text or "whisper" in c.text for c in chunks)


@pytest.mark.parametrize("engine", READERS)
def test_one_switch_takes_drama3_back_to_reading_the_words(engine, monkeypatch):
    # on since the owner's paired-tags listening test (2026-12-04); off, every reader reads the words as before
    assert tags.DRAMA3_PAIRED is True
    monkeypatch.setattr(tags, "DRAMA3_PAIRED", False)
    chunks = plan(engine, PAIRED_TEXT, markup=True)
    assert " ".join(c.text for c in chunks) == PAIRED_WORDS
    assert " ".join(c.source for c in chunks) == PAIRED_WORDS


def test_the_normaliser_takes_paired_tags_off_and_keeps_their_words():
    assert brackets("<soft>Hush</soft>, she said <slower><whisper>very slowly</whisper></slower>.") == (
        "Hush, she said very slowly.")


@pytest.mark.parametrize("engine", READERS)
def test_nested_paired_tags_are_both_found_and_both_given_with_the_switch(engine, monkeypatch):
    nested = "<slow><whisper>Very slow</whisper></slow> then."
    assert [p.tag for p in paired(nested)] == ["<slow>…</slow>", "<whisper>…</whisper>"]
    chunks = plan(engine, nested, markup=True)  # review cdc65b0: the outer pair was lost
    assert " ".join(c.text for c in chunks) == (nested if engine == "fish-drama3" else "Very slow then.")
    assert " ".join(c.source for c in chunks) == "Very slow then."


@pytest.mark.parametrize("engine", READERS)
def test_a_lowercase_tag_word_in_brackets_is_a_direction_even_mid_sentence(engine):
    # a known limit of the owner's rule (review cdc65b0, docs/markup.md): "[sad]" is the tag sad, not the word, so
    # it is never read; the Fish readers act on it, the others leave it out. Capitalise it ("[Sad]") to have it read.
    chunks = plan(engine, "He was [sad] that day.", markup=True)
    assert " ".join(c.source for c in chunks) == "He was that day."
    assert " ".join(c.text for c in chunks) == ("He was [sad] that day." if tags.vocabulary(engine)["free"]
                                                else "He was that day.")
    assert " ".join(c.text for c in plan(engine, "He was [Sad] that day.", markup=True)) == "He was Sad that day."
