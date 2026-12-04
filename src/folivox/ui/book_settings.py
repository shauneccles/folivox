"""A book's saved split (chapter depth), language and voices, kept per book beside its details.

The file is ``<data_dir>/book-settings/<book_id>.json``: ``{"depth": 1-6, "lang": code or null, "voices": "one" or
"cast"}`` (voices: read by one voice, or by its cast, several voices). It is apart from the
details file (``meta/<id>.json``) so resetting a book's details leaves its split and language alone. Whatever cannot be
read as a setting reads as the book's own: depth 2 and the language the book was read with.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from folivox.text.stress import MODES

DEPTHS = range(1, 7)  # the classic page's split depths
TAKES = range(1, 11)  # tries per fragment the owner may save for a book (the classic page's field, index.html:611)
QA_LEVELS = ("low", "standard", "high")  # pipeline.QA_LEVELS, in the order the page offers them
STRESS = MODES  # Russian reading aids (folivox.text.stress: none, yo, all)
VOICES = ("one", "cast")  # one voice reads the book, or its cast does (several voices)
SPEEDS = (0.8, 0.9, 1.0, 1.1, 1.2)  # the speeds the page offers (web copy.make.speeds)


@dataclass(frozen=True)
class BookSettings:
    depth: int = 2
    lang: str | None = None  # None: the book's own language
    voices: str = "one"
    everyone_else: str = ""  # the voice reading every character without one of their own; "": the narrator's
    # the owner's checks for a book whose text is hard to read (owner render controls); None: the render's own
    takes: int | None = None  # tries per fragment, 1-10
    qa_level: str | None = None  # low, standard or high
    stress: str | None = None  # Russian reading aids (text.stress.MODES); None: the render's own, yo
    # the reader, voice and speed it is read with (the settings rule, approved 2026-12-04); None: nothing saved, the
    # page's own ways (the browser's last reader, the voice it picks, speed 1.0)
    engine: str | None = None
    voice: str | None = None
    speed: float | None = None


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
    voices = raw.get("voices")
    everyone_else = raw.get("everyone_else")
    takes, qa_level, stress = raw.get("takes"), raw.get("qa_level"), raw.get("stress")
    engine, voice, speed = raw.get("engine"), raw.get("voice"), raw.get("speed")
    return BookSettings(depth if type(depth) is int and depth in DEPTHS else 2,
                        lang if isinstance(lang, str) and lang else None,
                        voices if voices in VOICES else "one",
                        everyone_else if isinstance(everyone_else, str) else "",
                        takes if type(takes) is int and takes in TAKES else None,
                        qa_level if qa_level in QA_LEVELS else None,
                        stress if stress in STRESS else None,
                        engine if isinstance(engine, str) and engine else None,
                        voice if isinstance(voice, str) and voice else None,
                        float(speed) if is_speed(speed) else None)


def is_speed(value) -> bool:
    """One of the speeds the page offers, as a JSON number (not a string or a boolean)."""
    return type(value) in (int, float) and value in SPEEDS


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


def carried(book, chosen: list[int], old: int, new: int) -> tuple[list[int], bool]:
    """Chapters chosen (1-based) at split ``old``, as the chapters at split ``new`` that hold their text, and whether
    those hold more text than was chosen (a chapter of a coarser split takes in its neighbours): the Make step says so
    before anything is made (review N1)."""
    if old == new:
        return list(chosen), False
    before = book.chapters(old)
    wanted = {id(b) for n in chosen if 1 <= n <= len(before) for b in before[n - 1].blocks}
    others = {id(b) for ch in before for b in ch.blocks} - wanted  # a heading made a block at one split is neither
    out, grew = [], False
    for n, ch in enumerate(book.chapters(new), 1):
        if any(id(b) in wanted for b in ch.blocks):
            out.append(n)
            grew = grew or any(id(b) in others for b in ch.blocks)
    return out, grew
