"""Word lists: the person's own and each book's pronunciation files, the names a book needs checked, and the rows the
"Words to check" section shows (one per name, with how it is said now and whether it has been heard)."""
from __future__ import annotations

import bisect
import csv
import io
import json
import os
import re
import threading
import xml.etree.ElementTree as ET
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from folivox.text import names
from folivox.text.pronounce import ACUTE, Entry, Lexicon, PronounceError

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
SOUNDS_LIMIT = 160  # the hidden phonemes of a word picked by ear
SOUNDS_TOO_LONG = "That word is too long to pick by ear."
SAY_EMPTY = "Type how to say it first."
SCOPE_BAD = "scope must be yours or book"
FILE_TOO_BIG = f"The file is too big: {PRONOUNCE_LIMIT} characters at most."
FILE_BAD = "This file isn't a word list. Use a CSV with the columns word, say, note, or a PLS file."
FILE_DOCTYPE = "This file can't be read: it declares a DOCTYPE or entities."
PHONEME_ALPHABET = "Only x-arpabet phonemes can be read, and this word has no respelling."
IMPORT_DUPLICATE = "This word is earlier in the file too; the first one was used."
FORMAT_BAD = "format must be csv or pls"
NOTE_LIMIT = 200
_FORMULA = ("=", "+", "-", "@")
_PLS_NS = "http://www.w3.org/2005/01/pronunciation-lexicon"
_ARPABET = "x-arpabet"
_COMMENT = re.compile(r"(^|\s)#.*$")
_SPLIT = re.compile(r"^(.*?)\s*(?:=>|->|=|\t)\s*(.*)$")
BOOKS_KEPT = 8  # books whose word counts are kept
_RUN = re.compile(rf"[\w{ACUTE}]+")  # a word as the entries' patterns see one (pronounce._WORD)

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


def check_say(word: str, say: str, phonemes: str | None = None) -> str:
    """The value to write for `say` (a respelling, or a value as the file has it), with `phonemes` (ARPAbet, from
    a pick by ear) kept hidden in front: `/phonemes/ | say`. Raises WordError."""
    if "#" in say or "\n" in say or "\r" in say or any(c in (phonemes or "") for c in "#/|\n\r") \
            or "<|" in say or "|>" in say:  # a reader's own control tags are never typed
        raise WordError(SAY_BAD)
    stored, shown = _parts(say) if phonemes is None else (phonemes, say)
    # a value as the file holds it (`/phonemes/ | respelling`): each part has its own limit
    if len(shown or "") > SAY_LIMIT or (stored is None and len(say) > SAY_LIMIT):
        raise WordError(SAY_TOO_LONG)
    if stored is not None and len(stored) > SOUNDS_LIMIT:
        raise WordError(SOUNDS_TOO_LONG)
    value = say if phonemes is None else f"/{phonemes.strip()}/ | {say}" if say else f"/{phonemes.strip()}/"
    try:
        Lexicon._entry(word, value, 1)
    except PronounceError as e:
        raise WordError(str(e)) from None
    return value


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


def _check_size(old: str, new: str) -> None:
    """Refuse a list over the limit only when the change grew it: an edit that shrinks one is always allowed."""
    if len(new) > PRONOUNCE_LIMIT and len(new) > len(old):
        raise WordError(f"The pronunciations are longer than {PRONOUNCE_LIMIT} characters")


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
        _check_size("\n".join(lines), text)
        _replace(path, text)
    return warnings_of(path)


# ---------------------------------------------------------------- taking a list away and bringing one in

@dataclass(frozen=True)
class Listed:
    word: str
    say: str  # as written: stress marks, «/…/» and «| respelling» kept
    note: str


def listed(path: Path) -> list[Listed]:
    """The file's entries in file order; comment-only lines and lines the parser refuses are left out."""
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        c = _COMMENT.search(line)
        body, note = (line[:c.start()], line[c.end(1) + 1:].strip()) if c else (line, "")
        m = _SPLIT.match(body.strip())
        if not m or not m.group(2).strip():
            continue
        word, say = m.group(1).strip(), m.group(2).strip()
        try:
            check_say(check_word(word), say)
        except WordError:
            continue
        out.append(Listed(word, say, note))
    return out


def _cell(value: str) -> str:
    return "'" + value if value.startswith(_FORMULA) else value


def to_csv(rows: list[Listed]) -> str:
    """A header and a row each, with a byte-order mark so a spreadsheet reads the UTF-8."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["word", "say", "note"])
    for r in rows:
        w.writerow([_cell(r.word), _cell(r.say), _cell(r.note)])
    return "\ufeff" + out.getvalue()


def _parts(say: str) -> tuple[str | None, str | None]:
    """(phonemes, respelling) of a value: «/K W OW1 TH/ | Quothe», «/K W/», or a respelling alone."""
    rich, _, other = (p.strip() for p in say.partition("|"))
    if rich.startswith("/") and rich.endswith("/") and len(rich) > 2:
        return rich[1:-1].strip(), other or None
    return None, other or rich


def to_pls(rows: list[Listed], lang: str) -> str:
    """The list as a W3C Pronunciation Lexicon (PLS 1.0): respellings as aliases, phonemes as x-arpabet."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<lexicon version="1.0" xmlns="{_PLS_NS}" alphabet="{_ARPABET}" xml:lang={quoteattr(lang)}>']
    for r in rows:
        phonemes, alias = _parts(r.say)
        inner = f"<grapheme>{escape(r.word)}</grapheme>"
        if phonemes:
            inner += f'<phoneme alphabet="{_ARPABET}">{escape(phonemes)}</phoneme>'
        if alias:
            inner += f"<alias>{escape(alias)}</alias>"
        out.append(f"  <lexeme>{inner}</lexeme>")
    out.append("</lexicon>")
    return "\n".join(out) + "\n"


@dataclass(frozen=True)
class Incoming:
    row: int
    word: str
    say: str
    note: str


@dataclass(frozen=True)
class Refusal:
    row: int
    word: str
    reason: str


def _plain(value: str) -> str:
    return " ".join(value.split())


def _read_csv(text: str) -> list[tuple[int, str, str, str]]:
    try:
        records = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error:
        raise WordError(FILE_BAD) from None
    head = [c.strip().lower() for c in records[0]] if records else []
    if head not in (["word", "say"], ["word", "say", "note"]):
        raise WordError(FILE_BAD)
    out = []
    for n, cells in enumerate(records[1:], start=2):
        cells = [c[1:] if c[:1] == "'" and c[1:2] in _FORMULA else c for c in cells]
        if not any(c.strip() for c in cells):
            continue
        cells = (cells + ["", "", ""])[:3]
        out.append((n, cells[0], cells[1], cells[2]))
    return out


def _read_pls(text: str) -> tuple[list[tuple[int, str, str, str]], list[Refusal]]:
    if re.search(r"<!(?:DOCTYPE|ENTITY)", text, re.IGNORECASE):
        raise WordError(FILE_DOCTYPE)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise WordError(FILE_BAD) from None
    local = lambda el: el.tag.rpartition("}")[2]  # noqa: E731 — the namespace is the file's business
    if local(root) != "lexicon":
        raise WordError(FILE_BAD)
    rows, refused = [], []
    lexemes = [el for el in root if local(el) == "lexeme"]
    for n, lexeme in enumerate(lexemes, start=1):
        kids = list(lexeme)
        graphemes = [_plain(k.text or "") for k in kids if local(k) == "grapheme"]
        alias = next((_plain(k.text or "") for k in kids if local(k) == "alias"), "")
        ph = next((k for k in kids if local(k) == "phoneme"), None)
        say = alias
        if ph is not None:
            if (ph.get("alphabet") or root.get("alphabet") or "").lower() == _ARPABET:
                say = f"/{_plain(ph.text or '')}/" + (f" | {alias}" if alias else "")
            elif not alias:
                refused.extend(Refusal(n, g, PHONEME_ALPHABET) for g in graphemes)
                continue
        rows.extend((n, g, say, "") for g in graphemes)
    return rows, refused


def read_import(data: bytes) -> tuple[list[Incoming], list[Refusal]]:
    """The rows a CSV or PLS file holds, each checked, and the rows refused with their reasons; a file that
    isn't a word list at all raises WordError."""
    if len(data) > PRONOUNCE_LIMIT * 4:
        raise WordError(FILE_TOO_BIG)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise WordError(FILE_BAD) from None
    if len(text) > PRONOUNCE_LIMIT:
        raise WordError(FILE_TOO_BIG)
    if text.lstrip().startswith("<"):
        raw, refused = _read_pls(text)
    else:
        raw, refused = _read_csv(text), []
    rows: list[Incoming] = []
    seen: set[str] = set()
    for n, word, say, note in raw:
        word, say = word.strip(), say.strip()
        try:
            word = check_word(word)
            if not say:
                raise WordError(SAY_EMPTY)
            check_say(word, say)
            if word.lower() in seen:
                raise WordError(IMPORT_DUPLICATE)
        except WordError as e:
            refused.append(Refusal(n, word, str(e)))
            continue
        seen.add(word.lower())
        rows.append(Incoming(n, word, say, re.sub(r"\s*[\r\n]+\s*", " ", note).strip()[:NOTE_LIMIT]))
    return rows, sorted(refused, key=lambda r: r.row)


@dataclass(frozen=True)
class Merged:
    added: int
    replaced: int
    kept: int
    refused: list[Refusal]


def merge(path: Path, rows: list[Incoming], refused: list[Refusal], replace: bool) -> Merged:
    """Put the rows in the file in one write: new words at the end, a word already there kept as it is unless
    `replace`. Every other line stays. A result over the limit raises and writes nothing."""
    added = replaced = kept = 0
    with _lock(path):
        old = path.read_text(encoding="utf-8") if path.is_file() else ""
        lines = old.splitlines()
        for r in rows:
            key = r.word.lower()
            at = [i for i, line in enumerate(lines) if _word_of(line) == key]
            if not at:
                lines.append(f"{r.word} = {r.say}" + (f"  # {r.note}" if r.note else ""))
                added += 1
                continue
            have = _SPLIT.match(_COMMENT.sub("", lines[at[0]]).strip())
            same = have is not None and have.group(2).strip() == r.say
            if same or not replace:
                kept += 1
                continue
            lines[at[0]] = f"{r.word} = {r.say}" + (f"  # {r.note}" if r.note else "")
            lines = [line for i, line in enumerate(lines) if i not in at[1:]]
            replaced += 1
        text = "\n".join(lines) + "\n" if lines else ""
        _check_size(old, text)
        if text != old:
            _replace(path, text)
    return Merged(added, replaced, kept, refused)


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


def _stamp(path: Path) -> tuple[int, int, int] | None:
    """A list file's version: a save replaces the file, so its inode changes too."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


@dataclass
class _Counted:
    stamp: object  # the book file's version
    tokens: Counter  # each word of the book, lower case and without stress marks, with how often it occurs
    vocab: list[str]  # those words, sorted, for a wildcard entry's prefix
    text: str  # the book's text, a block a line, for entries of more than one word
    lists: object = None  # the versions of the lists `counts` was made from
    counts: dict[str, int] = field(default_factory=dict)


def _index(book, stamp: object) -> _Counted:
    text = "\n".join(b.text for ch in book.chapters(max_depth=99) for b in ch.blocks)
    tokens = Counter(t.replace(ACUTE, "").lower() for t in _RUN.findall(text))
    return _Counted(stamp, tokens, sorted(tokens), text)


def _count(index: _Counted, entries: dict[str, Entry]) -> dict[str, int]:
    """How often each entry matches in the book, from one pass over its text: a one-word entry is looked up in the
    book's word counts; the rest (spaces, hyphens, apostrophes, dots) go into one pattern, longest first."""
    out: dict[str, int] = {}
    spans: list[tuple[str, Entry]] = []
    for key, e in entries.items():
        stem = e.word.rstrip("*").strip().replace(ACUTE, "").lower()
        parts = _RUN.findall(stem)
        if len(parts) == 1 and parts[0] == stem:
            if not e.wildcard:
                out[key] = index.tokens.get(stem, 0)
                continue
            at, n = bisect.bisect_left(index.vocab, stem), 0
            while at < len(index.vocab) and index.vocab[at].startswith(stem):
                n += index.tokens[index.vocab[at]]
                at += 1
            out[key] = n
        elif parts and all(p in index.tokens for p in parts[:-1]) and (
                e.wildcard or parts[-1] in index.tokens):
            spans.append((key, e))
        else:
            out[key] = 0  # a part of it is nowhere in the book
    if spans:
        found = Counter(m.lastgroup for m in _trie([e for _, e in spans]).finditer(index.text))
        out.update({key: found.get(f"e{i}", 0) for i, (key, _) in enumerate(spans)})
    return out


def _trie(entries: list[Entry]) -> re.Pattern:
    """One pattern for many entries that matches as their own patterns do, the longest first, built as a tree of
    their letters so each place in the text is tried once, not once per entry. Group ``e<i>`` marks entry i."""
    root: dict = {}
    for i, e in enumerate(entries):
        node = root
        for c in e.word.rstrip("*").strip().replace(ACUTE, "").lower():
            node = node.setdefault(c, {})
        node.setdefault("", []).append((i, e.wildcard))

    def emit(node: dict, first: bool) -> str:
        alts = [("" if first else f"(?:{ACUTE})?") + re.escape(c) + emit(kid, False)
                for c, kid in node.items() if c]
        ends = sorted(node.get("", ()), key=lambda t: not t[1])  # a wildcard is the longer word
        alts += [f"(?P<e{i}>)" + (rf"[\w{ACUTE}]*" if wild else rf"(?![\w{ACUTE}])") for i, wild in ends]
        return "(?:" + "|".join(alts) + ")"
    return re.compile(rf"(?<![\w{ACUTE}])" + emit(root, True), re.IGNORECASE)


class _Books:
    """The word counts of the last BOOKS_KEPT books asked about, each for one version of the book and its lists."""

    def __init__(self, cap: int = BOOKS_KEPT):
        self.cap = cap
        self._items: OrderedDict[str, _Counted] = OrderedDict()
        self._guard = threading.Lock()

    def counts(self, book_id: str, stamp: object, book, lists: object, entries: dict[str, Entry]) -> dict[str, int]:
        with self._guard:
            hit = self._items.get(book_id)
            if hit is not None and hit.stamp == stamp:
                self._items.move_to_end(book_id)
                if hit.lists == lists:
                    return hit.counts
        if hit is None or hit.stamp != stamp:
            hit = _index(book, stamp)
        counts = _count(hit, entries)
        with self._guard:
            hit.lists, hit.counts = lists, counts
            self._items[book_id] = hit
            self._items.move_to_end(book_id)
            while len(self._items) > self.cap:
                self._items.popitem(last=False)
        return counts


_books = _Books()


# ---------------------------------------------------------------- the rows

def saved_as(data_dir: Path, book_id: str, owner_pid: str, word: str) -> tuple[str, str | None, str | None]:
    """How ``word`` is saved for this book, as Words to check shows it: (the value as written, phonemes kept; its
    respelling, None when there is none to show; "book" or "yours", None when it is not saved)."""
    key = word.lower()
    for path, origin in ((book_file(data_dir, book_id), "book"), (person_file(data_dir, owner_pid), "yours")):
        if not path.is_file():
            continue
        e = next((e for e in Lexicon.load([path]).entries if e.word.lower() == key), None)
        if e is not None:
            return e.raw, e.plain or None, origin
    return "", None, None


def words_of(data_dir: Path, book_id: str, owner_pid: str, book, stamp: object, found: list[Found], show_all: bool,
             keep: tuple[str, ...] = (), listen: dict[str, list[dict]] | None = None) -> dict:
    """Every name found, and every word on either list that the book uses, each with how it is said now and whether it
    was heard. A listed word the book never uses is left out (it still applies when the book is made), unless it is
    in `keep`. `stamp`: the book file's version. `listen` (:func:`listen_of`): the fragments where a listed word may
    not sound as listed, by lower-case word; those rows come first, each with its `listen` list."""
    mine, own = person_file(data_dir, owner_pid), book_file(data_dir, book_id)
    yours = {e.word.lower(): e for e in Lexicon.load([mine]).entries} if mine.is_file() else {}
    books = {e.word.lower(): e for e in Lexicon.load([own]).entries} if own.is_file() else {}
    seen = heard(data_dir, book_id)
    keep = tuple(k.lower() for k in keep)
    rows: dict[str, dict] = {}
    for f in found:
        rows[f.word.lower()] = {"word": f.word, "count": f.count}
    listed = {**yours, **books}
    if any(key not in rows for key in listed):
        counts = _books.counts(book_id, stamp, book, (_stamp(mine), _stamp(own)), listed)
        for key, e in listed.items():
            if key not in rows and (counts.get(key, 0) > 0 or key in keep):
                rows[key] = {"word": e.word, "count": counts.get(key, 0)}
    for key, row in rows.items():
        entry, origin = (books[key], "book") if key in books else (yours.get(key), "yours" if key in yours else None)
        # a word picked by ear keeps its phonemes hidden: the row shows (and a typed edit replaces) the respelling
        # a word set by sound alone (typed in the file as phonemes) shows no respelling: never its phonemes
        tuned = bool(entry and entry.phonemes)
        row["say"] = (entry.plain or "" if tuned else entry.raw) if entry else ""
        if tuned:  # how it sounds travels hidden, so the sheet can play the word as saved
            row["tuned"] = True
            row["phonemes"] = entry.rich[1:-1].replace("][", " ")
            try:  # its loud part, for "loud on …" when a choice has the same respelling
                from folivox.text import readings

                r = readings.from_arpabet(row["phonemes"])
                parts = (entry.plain or "").lower().split("-")  # a part of the respelling shown, when it splits so
                row["loud"] = parts[r.stress] if len(parts) == len(r.syls) else readings.loud(r)
            except ValueError:
                pass
            if not entry.plain:
                row["by_sound"] = True
        row["from"] = origin
        row["heard"] = key in seen
        if listen and key in listen:
            row["listen"] = listen[key]
    ordered = sorted(rows.values(), key=lambda r: ("listen" not in r,
                                                   0 if r["from"] is None and not r["heard"] else 1, -r["count"],
                                                   r["word"].casefold()))
    shown = ordered if show_all else ordered[:LIMIT]
    return {"words": shown, "more": len(ordered) - len(shown), "lang": book.lang}


def listen_of(works: list[tuple[str, Path]]) -> dict[str, list[dict]]:
    """The fragments of a book's renders (`(job id, work folder)`) where the phoneme check heard a listed word
    otherwise than its entry (folivox.qa.phonemes): `{word: [{job, key, chapter, fragment, score}]}`, chapter and
    fragment counted from 1, the latest render's first."""
    from folivox.journal import Journal

    out: dict[str, list[dict]] = {}
    for job, work in works:
        if not (work / "journal.sqlite").exists():
            continue
        j = Journal(work)
        try:
            flags = j.word_flags()
        finally:
            j.close()
        for f in flags:
            item = {"job": job, "key": f["key"], "chapter": f["chapter"] + 1, "fragment": f["idx"] + 1,
                    "score": round(f["score"], 2)}
            rows = out.setdefault(f["word"].lower(), [])
            if not any(x["key"] == item["key"] for x in rows):
                rows.append(item)
    return out
