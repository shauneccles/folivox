"""Word lists: the person's own and each book's pronunciation files, the names a book needs checked, and the rows the
"Words to check" section shows (one per name, with how it is said now and whether it has been heard)."""
from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from folivox.text import names
from folivox.text.pronounce import Lexicon, PronounceError

PRONOUNCE_LIMIT = 100_000
LIMIT = 12  # names the section shows before "show all"
SAY_LIMIT = 60
WORD_LIMIT = 60
WORD_RE = re.compile(r"^[^\W\d_](?:[\w'’\-. ]*[\w'’.])?\*?$")
WORD_EMPTY = "Type a word first."
WORD_TOO_LONG = f"A word is at most {WORD_LIMIT} characters."
WORD_BAD = "A word is letters, with ' - . or spaces between them."
SAY_BAD = "Write how to say it on one line, without #."
SAY_TOO_LONG = f"Say it like is at most {SAY_LIMIT} characters."
SCOPE_BAD = "scope must be yours or book"
_COMMENT = re.compile(r"(^|\s)#.*$")
_SPLIT = re.compile(r"^(.*?)\s*(?:=>|->|=|\t)\s*(.*)$")
_COUNTS_CAP = 5000

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class WordError(ValueError):
    """A word or a pronunciation the lists refuse; the message is what the person reads."""


def _lock(path: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(str(path), threading.Lock())


# ---------------------------------------------------------------- where the lists live

def person_file(data_dir: Path, pid: str) -> Path:
    return data_dir / "pronounce" / "people" / f"{Path(pid).name}.txt"


def book_file(data_dir: Path, book_id: str) -> Path:
    return data_dir / "pronounce" / f"{Path(book_id).name}.txt"


def heard_file(data_dir: Path, book_id: str) -> Path:
    return data_dir / "pronounce" / f"{Path(book_id).name}.words.json"


def lexicon_files(data_dir: Path, owner_pid: str, book_id: str) -> tuple[Path, ...]:
    """What a render reads: the book owner's list, then the book's (which overrides it), those that exist."""
    return tuple(f for f in (person_file(data_dir, owner_pid), book_file(data_dir, book_id)) if f.is_file())


# ---------------------------------------------------------------- checking what is typed

def check_word(word: str) -> str:
    word = word.strip()
    if not word:
        raise WordError(WORD_EMPTY)
    if len(word) > WORD_LIMIT:
        raise WordError(WORD_TOO_LONG)
    if not WORD_RE.match(word):
        raise WordError(WORD_BAD)
    return word


def check_say(word: str, say: str) -> None:
    if "#" in say or "\n" in say or "\r" in say:
        raise WordError(SAY_BAD)
    if len(say) > SAY_LIMIT:
        raise WordError(SAY_TOO_LONG)
    try:
        Lexicon._entry(word, say, 1)
    except PronounceError as e:
        raise WordError(str(e)) from None


# ---------------------------------------------------------------- reading and writing a list

def _word_of(line: str) -> str | None:
    m = _SPLIT.match(_COMMENT.sub("", line).strip())
    return m.group(1).strip().lower() if m else None


def warnings_of(path: Path) -> list[str]:
    """The file's problems, as the page words them (the file is internal: «line 3»)."""
    if not path.is_file():
        return []
    return [w.replace(f"{path.name}:", "line ", 1) for w in Lexicon.load([path]).warnings]


def _replace(path: Path, text: str) -> None:
    if not text.strip():
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, path)


def set_entry(path: Path, word: str, say: str) -> list[str]:
    """Make `word` read as `say` in the file (an empty `say` removes it), leaving every other line as it was."""
    key = word.lower()
    with _lock(path):
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        out, placed = [], False
        for line in lines:
            if _word_of(line) != key:
                out.append(line)
            elif not placed and say:
                out.append(f"{word} = {say}")
                placed = True
        if say and not placed:
            out.append(f"{word} = {say}")
        text = "\n".join(out) + "\n" if out else ""
        if len(text) > PRONOUNCE_LIMIT:
            raise WordError(f"The pronunciations are longer than {PRONOUNCE_LIMIT} characters")
        _replace(path, text)
    return warnings_of(path)


def heard(data_dir: Path, book_id: str) -> set[str]:
    try:
        data = json.loads(heard_file(data_dir, book_id).read_text(encoding="utf-8"))
        return {str(w).lower() for w in data["heard"]}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def mark_heard(data_dir: Path, book_id: str, word: str) -> None:
    path = heard_file(data_dir, book_id)
    with _lock(path):
        words = heard(data_dir, book_id) | {word.lower()}
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_text(json.dumps({"heard": sorted(words)}, ensure_ascii=False), encoding="utf-8")
        os.replace(part, path)


# ---------------------------------------------------------------- the names a book needs

@dataclass(frozen=True)
class Found:
    word: str
    count: int


class Names:
    """The names of each book, found once per version of its file."""

    def __init__(self):
        self._cache: dict[str, tuple[int, list[Found]]] = {}
        self._guard = threading.Lock()

    def of(self, book_id: str, path: Path, book) -> list[Found]:
        stamp = path.stat().st_mtime_ns
        with self._guard:
            hit = self._cache.get(book_id)
        if hit and hit[0] == stamp:
            return hit[1]
        found = [Found(c.word, c.count) for c in
                 names.candidates(book, min_count=names.min_count_for(book.chars), lang=book.lang)]
        with self._guard:
            self._cache[book_id] = (stamp, found)
        return found


_counts: dict[tuple[str, str, int], tuple[object, int]] = {}


def _matches(book_id: str, book, pattern: re.Pattern) -> int:
    """How often an entry's pattern matches in the book (kept while the same book object is loaded)."""
    key = (book_id, pattern.pattern, pattern.flags)
    hit = _counts.get(key)
    if hit and hit[0] is book:
        return hit[1]
    n = sum(len(pattern.findall(b.text)) for ch in book.chapters(max_depth=99) for b in ch.blocks)
    if len(_counts) > _COUNTS_CAP:
        _counts.clear()
    _counts[key] = (book, n)
    return n


# ---------------------------------------------------------------- the rows

def words_of(data_dir: Path, book_id: str, owner_pid: str, book, found: list[Found], show_all: bool) -> dict:
    """Every name found and every word on either list, each with how it is said now and whether it was heard."""
    yours = {e.word.lower(): e for e in Lexicon.load([person_file(data_dir, owner_pid)]).entries} \
        if person_file(data_dir, owner_pid).is_file() else {}
    books = {e.word.lower(): e for e in Lexicon.load([book_file(data_dir, book_id)]).entries} \
        if book_file(data_dir, book_id).is_file() else {}
    seen = heard(data_dir, book_id)
    rows: dict[str, dict] = {}
    for f in found:
        rows[f.word.lower()] = {"word": f.word, "count": f.count}
    for entries in (yours, books):
        for key, e in entries.items():
            if key not in rows:
                rows[key] = {"word": e.word, "count": _matches(book_id, book, e.pattern)}
    for key, row in rows.items():
        entry, origin = (books[key], "book") if key in books else (yours.get(key), "yours" if key in yours else None)
        row["say"] = entry.raw if entry else ""
        row["from"] = origin
        row["heard"] = key in seen
    ordered = sorted(rows.values(), key=lambda r: (0 if r["from"] is None and not r["heard"] else 1, -r["count"],
                                                   r["word"].casefold()))
    shown = ordered if show_all else ordered[:LIMIT]
    return {"words": shown, "more": len(ordered) - len(shown), "lang": book.lang}
