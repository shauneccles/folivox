"""A book's saved split (chapter depth) and language, kept per book beside its details.

The file is ``<data_dir>/book-settings/<book_id>.json``: ``{"depth": 1-6, "lang": code or null}``. It is apart from the
details file (``meta/<id>.json``) so resetting a book's details leaves its split and language alone. Whatever cannot be
read as a setting reads as the book's own: depth 2 and the language the book was read with.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

DEPTHS = range(1, 7)  # the classic page's split depths


@dataclass(frozen=True)
class BookSettings:
    depth: int = 2
    lang: str | None = None  # None: the book's own language


def settings_file(data_dir: Path, book_id: str) -> Path:
    return Path(data_dir) / "book-settings" / f"{Path(book_id).name}.json"


def load(data_dir: Path, book_id: str) -> BookSettings:
    try:
        raw = json.loads(settings_file(data_dir, book_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return BookSettings()
    if not isinstance(raw, dict):
        return BookSettings()
    depth = raw.get("depth")
    lang = raw.get("lang")
    return BookSettings(depth if type(depth) is int and depth in DEPTHS else 2,
                        lang if isinstance(lang, str) and lang else None)


def save(data_dir: Path, book_id: str, settings: BookSettings) -> None:
    f = settings_file(data_dir, book_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    part = f.with_suffix(".json.part")
    part.write_text(json.dumps(asdict(settings)), encoding="utf-8")
    os.replace(part, f)


def apply(data_dir: Path, book_id: str, book) -> None:
    """The saved language, on a book just read from its file."""
    lang = load(data_dir, book_id).lang
    if lang:
        book.lang = lang


def at_split(book, chapters: list[int], old: int, new: int) -> list[int]:
    """Chapters chosen (1-based) at split ``old``, as the chapters at split ``new`` that hold the same text: Try again
    and a voice's re-render follow the book's saved split without choosing other text (review m2)."""
    if old == new:
        return list(chapters)
    before = book.chapters(old)
    wanted = {id(b) for n in chapters if 1 <= n <= len(before) for b in before[n - 1].blocks}
    return [n for n, ch in enumerate(book.chapters(new), 1) if any(id(b) in wanted for b in ch.blocks)]


def replanned(data_dir: Path, book_id: str, book, chapters: list[int], options: dict) -> tuple[list[int], dict]:
    """An ended job's chapters and options, moved to the book's split as saved now: the saved split wins."""
    depth = load(data_dir, book_id).depth
    old = options.get("depth", 2)
    old = old if type(old) is int and old in DEPTHS else 2
    return at_split(book, [int(n) for n in chapters], old, depth), {**options, "depth": depth}
