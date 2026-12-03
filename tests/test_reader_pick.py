"""The studio's choice of reader for a guest's book (folivox.ui.reader_pick), the book's share of dialogue and the
line the readers are compared on (folivox-notes docs/superpowers/specs/2026-12-03-reader-choice-design.md)."""

from folivox.book import Block, BlockKind, Book, Section
from folivox.ui import reader_pick as rp
from folivox.ui.reader_pick import Pick, Reader


def book(*paras: str, kind=BlockKind.PARAGRAPH) -> Book:
    return Book(title="T", lang="en", sections=[Section(title="One", blocks=[Block(kind, p) for p in paras])])


THREE = [Reader("cosyvoice3"), Reader("voxcpm2"), Reader("fish-s2")]


def test_the_first_reader_in_the_order_is_picked():
    assert rp.pick(THREE, rp.DEFAULT_ORDER, 0.0) == Pick("voxcpm2", "order")
    assert rp.pick(THREE, ("fish-s2",), 0.0) == Pick("fish-s2", "order")
    # readers the order does not name come after it, as they were given
    assert [r.name for r in rp.ordered(THREE, ("fish-s2",))] == ["fish-s2", "cosyvoice3", "voxcpm2"]


def test_filters_drop_readers_that_cannot_read_the_book_or_run():
    readers = [Reader("cosyvoice3", runs=False), Reader("voxcpm2", speaks=False), Reader("fish-s2")]
    assert rp.pick(readers, rp.DEFAULT_ORDER, 0.0) == Pick("fish-s2", "order")
    assert [r.name for r in rp.ordered(readers, rp.DEFAULT_ORDER)] == ["fish-s2"]


def test_the_pick_never_lands_on_a_reader_the_voice_cannot_use():
    readers = [Reader("cosyvoice3"), Reader("voxcpm2", voice_ok=False), Reader("fish-s2", voice_ok=False)]
    assert rp.pick(readers, rp.DEFAULT_ORDER, 0.0) == Pick("cosyvoice3", "order")
    none = [Reader(r.name, voice_ok=False) for r in readers]
    assert rp.pick(none, rp.DEFAULT_ORDER, 0.0) is None
    assert rp.ordered(none, rp.DEFAULT_ORDER) == []


def test_drama3_is_picked_for_dialogue_only_with_its_terms_accepted():
    accepted = [*THREE, Reader("fish-drama3", terms="accepted")]
    assert rp.pick(accepted, rp.DEFAULT_ORDER, 0.5) == Pick("fish-drama3", "dialogue")
    assert rp.pick(accepted, rp.DEFAULT_ORDER, rp.DIALOGUE_SHARE) == Pick("fish-drama3", "dialogue")
    assert rp.pick(accepted, rp.DEFAULT_ORDER, 0.39) == Pick("voxcpm2", "order")
    due = [*THREE, Reader("fish-drama3", terms="due")]
    assert rp.pick(due, rp.DEFAULT_ORDER, 0.5) == Pick("voxcpm2", "order")
    assert [r.name for r in rp.ordered(due, rp.DEFAULT_ORDER)][-1] == "fish-drama3"  # still offered to compare


def test_drama3_is_skipped_in_the_order_unless_it_is_the_only_reader():
    readers = [Reader("cosyvoice3"), Reader("fish-drama3", terms="accepted")]
    assert rp.pick(readers, ("fish-drama3", "cosyvoice3"), 0.0) == Pick("cosyvoice3", "order")
    assert rp.pick([Reader("fish-drama3", terms="due")], rp.DEFAULT_ORDER, 0.0) == Pick("fish-drama3", "order")


def test_a_paid_reader_is_offered_but_never_picked():
    """Online readers go into the comparison with their cost (owner decision 2026-12-03); the studio never picks one."""
    readers = [Reader("openai", paid=True), Reader("cosyvoice3")]
    assert rp.pick(readers, ("openai", "cosyvoice3"), 0.0) == Pick("cosyvoice3", "order")
    # a paid reader comes after the free ones, whatever the order says
    assert [r.name for r in rp.ordered(readers, ("openai", "cosyvoice3"))] == ["cosyvoice3", "openai"]
    assert rp.pick([Reader("openai", paid=True)], rp.DEFAULT_ORDER, 0.0) is None
    # the filters hold for a paid reader too
    assert rp.ordered([Reader("openai", paid=True, speaks=False)], rp.DEFAULT_ORDER) == []


def test_a_reader_whose_terms_are_due_is_picked_only_when_nothing_else_passes():
    readers = [Reader("fish-s2", terms="due"), Reader("cosyvoice3")]
    assert rp.pick(readers, ("fish-s2", "cosyvoice3"), 0.0) == Pick("cosyvoice3", "order")
    assert rp.pick([Reader("fish-s2", terms="due")], rp.DEFAULT_ORDER, 0.0) == Pick("fish-s2", "order")


def test_dialogue_share_counts_letters_inside_quotes():
    said = "\u201cCome in,\u201d said he."  # 6 letters of 12 inside the quotes ("Comein," counts its comma)
    single = "\u2018I don\u2019t know,\u2019 she said."
    plain = "The rain kept on, and nobody went out that evening."
    b = book(said, single, plain)
    inside = len("\u201cComein,\u201d") + len("\u2018Idon\u2019tknow,\u2019")
    total = sum(len("".join(p.split())) for p in (said, single, plain))
    assert abs(rp.dialogue_share(b) - inside / total) < 1e-9
    # an apostrophe outside a quote opens nothing
    assert rp.dialogue_share(book("The dog\u2019s bowl was empty, and the cat\u2019s was full.")) == 0.0
    assert rp.dialogue_share(book()) == 0.0


PLAIN = ("The rain came down all through the night and into the grey morning. Nobody in the house wanted to go "
         "out. They sat by the fire and listened to the wind in the chimney.")


def test_the_line_is_whole_ordinary_sentences_of_about_150_characters():
    b = book("CHAPTER ONE", "It was not that he felt any emotion akin to love for Irene Adler.", PLAIN)
    line = rp.sample_line(b)
    assert 80 <= len(line) <= 220
    assert line.startswith("The rain came down") and "Adler" not in line and "CHAPTER" not in line
    assert line.endswith(".")


def test_the_line_falls_back_to_the_first_paragraph():
    long = "In 1887 " + "the long road ran on past the farms and the mills and the low stone walls " * 8 + "."
    line = rp.sample_line(book(long))
    assert len(line) <= 150 and long.startswith(line) and not line.endswith(" ")
    headings = rp.sample_line(book("A Very Short Title", kind=BlockKind.SUBTITLE))
    assert headings == "A Very Short Title"
    assert rp.sample_line(book()) == ""
