"""A book as the classic page and /api/v2 both show it: its details and its chapters at a split (review m4: shared
here, not reached for inside the classic app)."""
from __future__ import annotations


def chapter_rows(book, depth: int) -> list[dict]:
    cps = book.chars / book.estimated_seconds if book.estimated_seconds else 14.0
    return [{"n": i, "title": ch.title, "chars": ch.chars, "seconds": ch.chars / cps}
            for i, ch in enumerate(book.chapters(depth), 1)]


def summary(book_id: str, book, depth: int = 2, cover: str = "") -> dict:
    from folivox import lang as languages

    try:
        lang_name = languages.get(book.lang).native
    except ValueError:
        lang_name = book.lang
    return {"book_id": book_id, "title": book.title, "author": book.author, "lang": book.lang,
            "lang_name": lang_name, "format": book.source_format, "year": book.year, "has_cover": bool(book.cover),
            "cover": cover,
            "chars": book.chars, "estimated_seconds": book.estimated_seconds, "chapters": chapter_rows(book, depth),
            "warnings": list(getattr(book, "warnings", []) or [])}
