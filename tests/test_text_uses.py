"""Where a word is used in a book: whole words with their endings, a few sentences picked, found again by id."""
from folivox.book import Block, BlockKind, Book, Section
from folivox.text import uses as U


def _book(*chapters: list[str]) -> Book:
    return Book(title="T", authors=["A"], lang="en",
                sections=[Section(title=f"Chapter {i + 1}", blocks=[Block(BlockKind.PARAGRAPH, p) for p in paras])
                          for i, paras in enumerate(chapters)])


AHRIMAN = _book(["Ahriman's servants waited by the gate for a sign that would never come to them at all that night.",
                 "Night fell. The old priest spoke of Ahriman, lord of darkness, while the people listened in silence.",
                 "Nobody named the Ahrimanic cult aloud in the market or at the well, for fear of the priests."])


def test_endings_and_whole_words():
    found, total = U.uses(AHRIMAN, "Ahriman")
    assert total == 2
    assert {u.word for u in found} == {"Ahriman's", "Ahriman"}
    short = next(u for u in found if u.word == "Ahriman")
    assert short.before.endswith("spoke of ") and short.after.startswith(", lord")


def test_short_sentence_gets_the_one_before():
    book = _book(["The ships lay at anchor in the bay below the town. Then Telemachus spoke."])
    (use,), _ = U.uses(book, "Telemachus")
    assert use.lead == "The ships lay at anchor in the bay below the town."
    assert use.text == "The ships lay at anchor in the bay below the town. Then Telemachus spoke."


def test_long_sentence_cut_to_its_clauses():
    long = ("When the morning came, and the rosy-fingered dawn had spread her light across the wine-dark sea, "
            "and the men had eaten and drunk as much as they wished, and the fires had burned low on the shore, "
            "Telemachus rose from his seat and went down to the ships, and all the people followed him to the water, "
            "and the old men praised him as he went.")
    (use,), _ = U.uses(_book([long]), "Telemachus")
    assert len(use.text) < 260 and "Telemachus" in use.text and len(long) > 260


def test_a_long_sentence_with_no_comma_is_cut_at_a_space():
    words_ = ["and the old men walked down to the shore"] * 12
    long = "When the morning came " + " ".join(words_) + " and Telemachus rose from his seat " + " ".join(words_) + "."
    (use,), _ = U.uses(_book([long]), "Telemachus")
    assert len(long) > 2 * U.LONG and len(use.text) <= U.LONG + 40 and "Telemachus" in use.text


def test_picks_prefer_variety_and_stay_in_book_order():
    line = "In the hall of the palace, where the suitors feasted day after day, {} sat quietly beside the fire."
    book = _book([line.format("Penelope"), line.format("Penelope")], [line.format("Penelope")],
                 [line.format("Penelope"), line.format("Penelope")])
    found, total = U.uses(book, "Penelope")
    assert total == 5 and len(found) == 3
    assert [u.chapter for u in found] == [0, 1, 2]


def test_choices_play_in_a_sentence_the_saved_entry_applies_to():
    plural_first = _book(["The two Ahrimans of the old tales stood at the gate and waited for the dawn to come.",
                          "Ahriman's servants waited by the gate for a sign that would never come to them that night."])
    picked, _ = U.uses(plural_first, "Ahriman")
    assert picked[0].word == "Ahrimans"
    assert U.choose_in(plural_first, "Ahriman", picked) == picked[1].id  # 's takes the entry, a plural doesn't
    only_plural = _book(["The two Ahrimans of the old tales stood at the gate and waited for the dawn to come."])
    assert U.choose_in(only_plural, "Ahriman", U.uses(only_plural, "Ahriman")[0]) == U.SAY_IT
    assert U.say_it("Ahriman") == "Say it: Ahriman."
    # a wildcard entry changes every ending: a plural is a sentence it applies to
    assert U.choose_in(only_plural, "Ahriman*", U.uses(only_plural, "Ahriman")[0]) != U.SAY_IT


def test_ids_round_trip():
    found, _ = U.uses(AHRIMAN, "Ahriman")
    for u in found:
        again = U.use_by_id(AHRIMAN, "Ahriman", u.id)
        assert again is not None and again.text == u.text


def test_bad_ids():
    found, _ = U.uses(AHRIMAN, "Ahriman")
    real = found[0].id
    for bad in ("c9.b0.0", "c0.b0.7", "x", "", "c0.b99.0"):
        assert U.use_by_id(AHRIMAN, "Ahriman", bad) is None, bad
    assert U.use_by_id(AHRIMAN, "Persephone", real) is None
