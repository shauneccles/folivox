import time
from collections import Counter

from folivox import lang as languages
from folivox.book import Block, BlockKind, Book, Section
from folivox.text import names

LECTURE = ("He spoke of the Mystery of Golgotha. Then, as Zarathustra rose, the soul turned to Lucifer: "
           "\"Zarathustra,\" he said, \"is cold.\" The powers of Zarathustra and the Mystery of Golgotha meet. ")


def one_block(text):
    return Book(title="Lecture", lang="en", sections=[Section(blocks=[Block(BlockKind.PARAGRAPH, text)])])


def reference(book, min_count=3):
    """names.candidates before the window fix: the pattern searched in the whole block before each word."""
    code = book.lang
    skip = names._COMMON | {m.lower() for m in getattr(languages.get(code), "months", ())}
    capital: Counter[str] = Counter()
    lower: Counter[str] = Counter()
    for chapter in book.chapters(max_depth=99):
        for block in chapter.blocks:
            text = block.text
            for m in names._WORD.finditer(text):
                word = names._POSSESSIVE.sub("", m.group(0))
                if len(word) < 3:
                    continue
                if word[0].isupper() and not word.isupper():
                    if not names._SENTENCE_START.search(text[:m.start()]):
                        capital[word] += 1
                elif word[0].islower():
                    lower[word] += 1
    out = []
    for word, n in capital.items():
        if n < min_count or word.lower() in skip:
            continue
        if lower[word.lower()] > 0.1 * (n + lower[word.lower()]):
            continue
        out.append(names.Candidate(word, n))
    return sorted(out, key=lambda c: (-c.count, c.word))


def test_the_window_finds_what_the_whole_block_found():
    book = one_block(LECTURE * 40)
    found = names.candidates(book, min_count=2)
    assert found and found == reference(book, min_count=2)


def test_a_pasted_text_with_no_paragraph_breaks_is_read_in_linear_time(monkeypatch):
    seen, real = [], names._SENTENCE_START

    class Spy:
        def search(self, s):
            seen.append(len(s))
            return real.search(s)

    monkeypatch.setattr(names, "_SENTENCE_START", Spy())
    book = one_block(LECTURE * 1500)  # about 300k characters in one block
    t0 = time.perf_counter()
    found = {c.word for c in names.candidates(book)}
    assert max(seen) <= names.LOOKBEHIND
    assert time.perf_counter() - t0 < 3.0  # the whole-block search took minutes here
    assert {"Zarathustra", "Golgotha"} <= found


def test_a_short_book_lists_names_used_twice():
    assert (names.min_count_for(99_999), names.min_count_for(100_000)) == (2, 3)
