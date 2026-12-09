"""Chapters as they finish.

With a chapter outbox set (``folivox render --chapter-outbox``, ``FOLIVOX_CHAPTER_OUTBOX`` or ``[output]
chapter_outbox`` in config.toml, :func:`folivox.config.chapter_outbox`), a render writes each chapter as soon as its
last fragment is done, as ``<outbox>/<book stem>/NNN - <chapter title>.m4a`` (AAC, tagged with the chapter and the
book), and rewrites ``book.json`` beside it: ``{"title", "author", "series", "chapter_count", "chapters": [{"n",
"title", "file", "duration"}], "done"}``, ``done`` true once the whole book is written. A program watching the
folder can take the chapters as they appear. Every file is written under a hidden name in the same folder and renamed,
so a reader never sees half of one. Unset, for a preview, or for a render with ``RenderOptions.outbox`` off (a studio
guest's book, kept for download only), nothing is written. Writing to the outbox never stops a render: a chapter that
cannot be written (ffmpeg fails, the disk is full) is a warning, and book.json goes on without it (a program watching
it then sees fewer chapters than chapter_count once the book is done), while the m4b is still made. A changed chapter
that cannot be written again takes its earlier file out too, so the old recording is never delivered as the new one.

Chapters are numbered by the render's own plan: only chapters that read something count (a heading-only section is
skipped, as in the m4b), and a render of some chapters numbers those 1..N. So re-rendering a subset of a book before the
earlier render was delivered numbers its files afresh in the same folder.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from folivox import timing
from folivox.audio import assemble
from folivox.audio.assemble import (
    COVER_ARGS,
    JOIN_TIMESTAMPS,
    BookMeta,
    ChapterAudio,
    concat_path,
    grouping,
    run,
    safe_name,
)
from folivox.pipeline import COMMENT_LIMIT

# A chapter finished once nothing is left to read (the render's last, as a rule) that lasts at least SPLIT_SECONDS is
# AAC-encoded in parts of at least PART_SECONDS (at most MAX_PARTS) at once, and the parts' packets joined. ffmpeg's
# AAC encoder runs on one core at about 70 times real time: on a 31-minute chapter it was about half of what a render
# spent after its last fragment (2026-12-06, folivox-notes docs/perf/2026-12-06-folivox-python). Each part keeps its
# encoder's priming and last-frame padding, as each chapter of the m4b does: under a frame of silence each, at the cut,
# which is the quietest 20 ms near the part's end.
SPLIT_SECONDS = 600.0
PART_SECONDS = 240.0
MAX_PARTS = 4
QUIET_DBFS = -50.0  # a cut needs 20 ms this quiet within 5 s of the even split, or the chapter is encoded in one go


class Outbox:
    def __init__(self, folder: Path, journal, meta: BookMeta, cover: bytes | None, bitrate: str, events):
        self.folder, self.journal, self.meta, self.cover, self.bitrate = folder, journal, meta, cover, bitrate
        self.events = events
        # journal chapter index -> file number, 1..N without gaps: a chapter with no fragments makes no audio
        heard = [ci for ci, _ in journal.chapters() if journal.chunks(ci)]
        self.numbers = {ci: n for n, ci in enumerate(heard, 1)}
        self.count = len(heard)
        self.chapters: dict[int, dict] = {}
        try:
            old = json.loads((folder / "book.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for c in old.get("chapters", []):
            if not (folder / c.get("file", "")).is_file():
                continue
            if c.get("n", 0) <= self.count:
                self.chapters[c["n"]] = c
            else:  # the book has fewer chapters now
                (folder / c["file"]).unlink(missing_ok=True)
        try:
            self._write(done=False)  # a book rendered again is not done until this render ends
        except OSError as e:
            self._warn("The chapter outbox's book.json could not be marked unfinished", e)

    @classmethod
    def open(cls, journal, opts, details, events) -> Outbox | None:
        """The render's outbox (after the plan, which sets the chapters), or None when chapters are not written.
        ``details()`` gives the book's (BookMeta, cover), read only when chapters are written; the render's ``events``
        take its warnings."""
        from folivox import config

        root = opts.chapter_outbox or config.chapter_outbox()
        if not root or opts.preview or not opts.outbox:
            return None
        stem = getattr(opts, "outbox_stem", "") or opts.output.stem
        base = getattr(opts, "outbox_staging", None) or Path(root).expanduser()  # a re-make's chapters wait aside
        return cls(Path(base) / stem, journal, *details(), opts.bitrate, events)

    def _warn(self, what: str, error: Exception) -> None:
        self.events.warning(f"{what}: {' '.join(str(error).split())[:500]}")

    def publish(self, ci: int, chapter: ChapterAudio, sig: str) -> None:
        """Journal chapter ``ci`` into the outbox; an unchanged chapter that is already there is left alone."""
        n = self.numbers[ci]
        name = f"{n:03d} - {safe_name(chapter.title) or f'Chapter {n}'}.m4a"
        cover = hashlib.sha1(self.cover).hexdigest() if self.cover else ""
        same = json.dumps([sig, name, self.count, asdict(self.meta), self.bitrate, cover])
        key = hashlib.sha1(same.encode()).hexdigest()
        old = self.chapters.get(n)
        if old and old["file"] == name and self.journal.meta(f"outbox_{n}") == key:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with timing.stage("encode"):
                self._encode(n, chapter, self.folder / name)
        except (OSError, RuntimeError) as e:  # ffmpeg failed, or the disk is full: the render goes on without it
            if old:  # the file there is the chapter before this render changed it: not to be delivered as this one
                self._withdraw(n)
            self._warn(f"Chapter {n} ({chapter.title}) was not written for delivery; the audiobook still is", e)
            return
        if old and old["file"] != name:
            (self.folder / old["file"]).unlink(missing_ok=True)
        self.chapters[n] = {"n": n, "title": chapter.title, "file": name, "duration": round(chapter.duration, 3)}
        self.journal.set_meta(**{f"outbox_{n}": key})
        try:
            self._write(done=False)
        except OSError as e:  # listed by the next write that succeeds
            self._warn(f"The chapter outbox's book.json could not list chapter {n}", e)

    def streams(self, built: list[int]) -> list[Path] | None:
        """The chapter file of each journal chapter in ``built``, in order, when every one is here as this render wrote
        or confirmed it (same audio, bitrate and tags): the m4b is then made of these streams, not a second AAC encode
        of the same audio. None when any is missing (a chapter that could not be written)."""
        files = [self.folder / c["file"] if (c := self.chapters.get(self.numbers.get(ci, 0))) else None for ci in built]
        return files if all(f is not None and f.is_file() for f in files) else None

    def _withdraw(self, n: int) -> None:
        """Chapter ``n`` out of delivery: book.json stops listing it (by rename), then its file goes."""
        gone = self.chapters.pop(n)
        self.journal.set_meta(**{f"outbox_{n}": ""})
        try:
            self._write(done=False)
            (self.folder / gone["file"]).unlink(missing_ok=True)
        except OSError as e:  # still listed: the next write that succeeds drops it, and finish() removes the file
            self._warn(f"The chapter outbox could not take out the old chapter {n}", e)

    def finish(self, built: set[int]) -> None:
        """The book is written: only journal chapters ``built`` remain listed, and book.json says done."""
        try:
            for n in set(self.chapters) - {self.numbers[ci] for ci in built}:
                (self.folder / self.chapters.pop(n)["file"]).unlink(missing_ok=True)
            self._write(done=True)
        except OSError as e:
            self._warn("The chapter outbox's book.json could not be marked done; the book is delivered once it is", e)

    def _encode(self, n: int, chapter: ChapterAudio, out: Path) -> None:
        m = self.meta
        tags = {"title": chapter.title, "album": m.title, "artist": m.author, "album_artist": m.author,
                "track": f"{n}/{self.count}", "genre": m.genre or "Audiobook", "composer": m.narrator, "date": m.year,
                "comment": m.comment[:COMMENT_LIMIT], "grouping": grouping(m)}
        with tempfile.TemporaryDirectory() as tmp:
            # in parts only once nothing is left to read: before that this runs on the finisher thread beside the
            # reader, where parts save nothing and compete with it (review L4, 2026-12-06)
            joined = None if self.journal.pending() else aac_parts(chapter, Path(tmp), self.bitrate)
            if joined is None:
                args, codec = ["-i", str(chapter.path)], assemble.aac_codec(self.bitrate)
            else:
                # each packet one frame on (see assemble.JOIN_TIMESTAMPS): the parts' own timestamps leave the
                # timeline short of the packets at every cut
                args = ["-f", "concat", "-safe", "0", "-i", str(joined)]
                codec = ["-c:a", "copy", "-bsf:a", JOIN_TIMESTAMPS]
            maps = ["-map", "0:a"]
            if self.cover:
                cov = Path(tmp) / "cover.img"
                cov.write_bytes(self.cover)
                args += ["-i", str(cov)]
                maps += ["-map", "1:v", *COVER_ARGS]
            meta = [a for k, v in tags.items() if v for a in ("-metadata", f"{k}={v}")]
            part = out.with_name(f".{out.name}.part")
            try:
                run([*args, *maps, *codec, *meta, "-movflags", "+faststart", "-f", "mp4", str(part)])
                if not part.exists() or part.stat().st_size == 0:
                    raise RuntimeError("ffmpeg produced an empty file")
                os.replace(part, out)
            finally:
                part.unlink(missing_ok=True)

    def _write(self, done: bool) -> None:
        book = {"title": self.meta.title, "author": self.meta.author, "series": self.meta.series,
                "chapter_count": self.count, "chapters": [self.chapters[n] for n in sorted(self.chapters)],
                "done": done}
        self.folder.mkdir(parents=True, exist_ok=True)
        part = self.folder / ".book.json.part"
        part.write_text(json.dumps(book, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(part, self.folder / "book.json")


def deliver(staged: Path, folder: Path) -> None:
    """A re-make's chapters, written aside (``RenderOptions.outbox_staging``), delivered once its file became the book
    (re-review R6): each chapter lands under a hidden name and is renamed, book.json goes last, and the chapters it no
    longer lists go after it. Nothing staged (delivery off, or nothing written): nothing changes."""
    import shutil

    listed = staged / "book.json"
    if not listed.is_file():
        shutil.rmtree(staged, ignore_errors=True)
        return
    book = json.loads(listed.read_text(encoding="utf-8"))
    keep = {c.get("file") for c in book.get("chapters", [])}
    folder.mkdir(parents=True, exist_ok=True)
    for f in sorted(staged.iterdir()):
        if f.name == "book.json" or f.name.startswith(".") or not f.is_file():
            continue
        part = folder / f".{f.name}.part"
        shutil.copyfile(f, part)
        os.replace(part, folder / f.name)
    part = folder / ".book.json.part"
    shutil.copyfile(listed, part)
    os.replace(part, folder / "book.json")
    for f in folder.iterdir():
        if f.is_file() and not f.name.startswith(".") and f.name != "book.json" and f.name not in keep:
            f.unlink(missing_ok=True)
    shutil.rmtree(staged, ignore_errors=True)


def _cuts(path: Path, parts: int) -> list[int] | None:
    """Where to cut a chapter into ``parts``: for each cut, the middle of the quietest 20 ms within 5 s of the even
    split (the pause between two fragments, as a rule), in samples. None when one of them is louder than
    :data:`QUIET_DBFS` (music, ambience, a long fragment): the gap a cut leaves would be heard (review L5,
    2026-12-06)."""
    import numpy as np
    import soundfile as sf

    with sf.SoundFile(str(path)) as f:
        n, sr = f.frames, f.samplerate
        frame, reach = max(1, sr // 50), min(5 * sr, n // (2 * parts))
        cuts = []
        for k in range(1, parts):
            start = max(0, n * k // parts - reach)
            f.seek(start)
            x = f.read(2 * reach, dtype="float32", always_2d=True).mean(axis=1)
            m = len(x) // frame
            if m == 0:
                return None
            power = np.square(x[:m * frame]).reshape(m, frame).mean(axis=1)
            at = int(np.argmin(power))
            if power[at] > 10 ** (QUIET_DBFS / 10):
                return None
            cuts.append(start + at * frame + frame // 2)
    return cuts


def aac_parts(chapter: ChapterAudio, tmp: Path, bitrate: str) -> Path | None:
    """A long chapter (:data:`SPLIT_SECONDS`) encoded in parts at once: the concat list of the parts' .m4a files, to
    be joined by copying their packets; None for a chapter encoded in one go."""
    if chapter.duration < SPLIT_SECONDS:
        return None
    parts = max(2, min(MAX_PARTS, int(chapter.duration // PART_SECONDS)))
    import soundfile as sf

    n = sf.info(str(chapter.path)).frames
    cuts = _cuts(chapter.path, parts)
    if cuts is None:
        return None
    bounds = [0, *cuts, n]
    files = [tmp / f"part{i}.m4a" for i in range(parts)]

    def encode(i: int) -> None:
        run(["-i", str(chapter.path), "-map", "0:a",
             "-af", f"atrim=start_sample={bounds[i]}:end_sample={bounds[i + 1]},asetpts=PTS-STARTPTS",
             *assemble.aac_codec(bitrate), "-f", "mp4", str(files[i])])

    with ThreadPoolExecutor(max_workers=parts, thread_name_prefix="folivox-aac") as pool:
        list(pool.map(encode, range(parts)))
    joined = tmp / "parts.txt"
    joined.write_text("".join(f"file '{concat_path(p)}'\n" for p in files), encoding="utf-8")
    return joined
