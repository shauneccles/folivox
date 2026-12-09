"""Chapters as they finish: with a chapter outbox set, a render writes each chapter as an m4a to
<outbox>/<book stem>/ as soon as its last fragment is done, and book.json beside it lists what is there.
"""

import json
import os
import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from folivox import config, pipeline
from folivox import voices as catalog
from folivox.book import Block, BlockKind, Book, Section
from folivox.pipeline import Cancelled, Events, RenderOptions, render
from folivox.text.chunk import ChunkOptions
from folivox.tts import builds, fish_check
from folivox.tts.base import TTSEngine
from folivox.tts.builds import Hardware

pytestmark = pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffmpeg is needed to build the audiobook")

ONE = "Anna said hello to everyone. Then the door closed behind her."
TWO = "The second chapter is short. It ends here."
FIRST = "001 - One the start.m4a"
SECOND = "002 - Two.m4a"


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("FOLIVOX_WORK_DIR", raising=False)
    monkeypatch.setattr(catalog, "user_voices_dir", lambda: tmp_path / "voices")
    config.load.cache_clear()
    yield
    config.load.cache_clear()


@pytest.fixture
def outbox(tmp_path, monkeypatch):
    path = tmp_path / "audiobooks" / ".chapters"
    monkeypatch.setenv("FOLIVOX_CHAPTER_OUTBOX", str(path))
    return path


class Tone(TTSEngine):
    """A local engine that reads every fragment as half a second of tone."""

    name = "tone"

    def synthesize_audio(self, text, voice, seed, speed):
        return (0.3 * np.sin(np.linspace(0, 1000, self.sample_rate // 2))).astype(np.float32), 0.0


@pytest.fixture(autouse=True)
def tone(monkeypatch):
    monkeypatch.setattr(pipeline, "load_engine", lambda opts, events: Tone())


@pytest.fixture
def local_fish(monkeypatch):
    """A Fish render without a Fish build: the build checks pass and the engine is a tone."""
    monkeypatch.setattr(fish_check, "check", lambda opts, events: None)
    monkeypatch.setattr(builds, "detect_hardware", lambda: Hardware("darwin", "arm64", 64.0, 50.0))


def write_wav(path, seconds=8.0, sr=16000):
    pcm = (3000 * np.sin(np.linspace(0, 3000, int(sr * seconds)))).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def make_book(*first):
    paragraphs = first or (ONE,)
    return Book(title="The Book", authors=["Ann Writer"], lang="en", annotation="A short book.",
                sections=[Section(title="One: the start", blocks=[Block(BlockKind.PARAGRAPH, p) for p in paragraphs]),
                          Section(title="Two", blocks=[Block(BlockKind.PARAGRAPH, TWO)])])


def options(tmp_path, tts="cosyvoice3", **kw):
    return RenderOptions(output=tmp_path / "audiobooks" / "Ann Writer - The Book.m4b", tts=tts, qa=False,
                         voice_wav=write_wav(tmp_path / "main.wav"), voice_text="Hello there.", stress="none",
                         work_dir=tmp_path / "work", meta={"series": "Tales", "series_part": "2"}, **kw)


def book_json(folder):
    return json.loads((folder / "book.json").read_text(encoding="utf-8"))


def tags(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    fmt = json.loads(out)["format"]
    return {k.lower(): v for k, v in fmt.get("tags", {}).items()} | {"duration": float(fmt["duration"])}


class Watch(Events):
    """Notes what the outbox holds once chapter 1 is in it, looking from the first fragment of chapter 2 (chapter 1 is
    finished on another thread while chapter 2 is read); with ``stop``, stops the render (as the studio's Stop does)
    then."""

    def __init__(self, folder, stop=False):
        self.folder, self.stop, self.seen = folder, stop, None

    def chunk_started(self, chunk):
        if chunk.chapter == 1 and self.seen is None:
            for _ in range(200):
                if (self.folder / FIRST).exists() and (self.folder / "book.json").exists():
                    break
                time.sleep(0.05)
            self.seen = (book_json(self.folder), sorted(os.listdir(self.folder)))

    def cancelled(self):
        return self.stop and (self.folder / FIRST).exists()


def test_chapter_one_is_written_while_chapter_two_is_read(tmp_path, outbox):
    folder = outbox / "Ann Writer - The Book"
    watch = Watch(folder)
    out = render(make_book(), options(tmp_path), watch)

    early, files = watch.seen
    assert files == [FIRST, "book.json"]
    assert early["done"] is False and early["chapter_count"] == 2
    assert [(c["n"], c["title"], c["file"]) for c in early["chapters"]] == [(1, "One: the start", FIRST)]

    assert out.exists()  # the whole book is still written as before
    done = book_json(folder)
    assert {k: done[k] for k in ("title", "author", "series", "chapter_count", "done")} == {
        "title": "The Book", "author": "Ann Writer", "series": "Tales", "chapter_count": 2, "done": True}
    assert [(c["n"], c["title"], c["file"]) for c in done["chapters"]] == [(1, "One: the start", FIRST),
                                                                           (2, "Two", SECOND)]
    assert sorted(os.listdir(folder)) == [FIRST, SECOND, "book.json"]  # no temporary file left behind
    for n, c in enumerate(done["chapters"], 1):
        t = tags(folder / c["file"])
        assert (t["title"], t["album"], t["artist"], t["album_artist"], t["track"]) == (
            c["title"], "The Book", "Ann Writer", "Ann Writer", f"{n}/2")
        assert t["comment"] == "A short book."
        assert abs(t["duration"] - c["duration"]) < 0.2


LONG = [f"Paragraph {i} of the long chapter reads on and on, past where it should stop." for i in range(60)]


def long_last_book(*middle):
    """A short first chapter, then ``middle`` (sections), then a long last chapter."""
    b = make_book()
    b.sections[-1] = Section(title="Two", blocks=[Block(BlockKind.PARAGRAPH, p) for p in LONG])
    b.sections[1:1] = list(middle)
    return b


def test_a_long_chapter_is_encoded_in_parts_side_by_side(tmp_path, outbox, monkeypatch):
    """2026-12-06: a long chapter's AAC is the last thing a render waits for (about half the tail after the last
    fragment on a 31-minute chapter: ffmpeg's AAC encoder runs on one core). A chapter of at least SPLIT_SECONDS is
    encoded in parts of at least PART_SECONDS at once, cut in its quietest moments, and the parts' packets joined, as
    the m4b joins chapters."""
    from folivox import outbox as outbox_mod

    monkeypatch.setattr(outbox_mod, "SPLIT_SECONDS", 4.0, raising=False)
    monkeypatch.setattr(outbox_mod, "PART_SECONDS", 1.0, raising=False)
    real, lock = outbox_mod.run, threading.Lock()
    state = {"now": 0, "most": 0, "aac": 0}

    def counting(args, *a, **k):
        aac = "aac" in args
        with lock:
            state["aac"] += aac
            state["now"] += aac
            state["most"] = max(state["most"], state["now"])
        try:
            if aac:
                time.sleep(0.2)  # long enough to be seen side by side
            return real(args, *a, **k)
        finally:
            with lock:
                state["now"] -= aac

    monkeypatch.setattr(outbox_mod, "run", counting)
    folder = outbox / "Ann Writer - The Book"
    out = render(long_last_book(), options(tmp_path), Events())

    assert state["most"] > 1  # parts encoded at the same time
    done = book_json(folder)
    last = done["chapters"][-1]
    t = tags(folder / last["file"])
    # the parts joined play as long as the chapter, give or take a frame of priming and one of padding per cut
    assert last["duration"] > 4.0 and abs(t["duration"] - last["duration"]) < 0.2 + 3 * 2 * 1024 / 24000
    assert (t["title"], t["track"], t["album"]) == ("Two", "2/2", "The Book")
    assert out.exists()


def m4b_timeline(path):
    """The m4b's chapter marks (s) and its sound packets' timestamps (s), as ffprobe reads them."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_chapters", "-show_entries",
                          "packet=pts_time", "-of", "json", str(path)], capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)
    return [float(c["start_time"]) for c in data["chapters"]], [float(p["pts_time"]) for p in data["packets"]]


def test_the_m4b_chapter_marks_follow_the_timeline_of_chapters_encoded_in_parts(tmp_path, outbox, monkeypatch):
    """Review H2 (2026-12-06): the join of a chapter's parts kept each part's timestamps, so at every cut the timeline
    fell short of the packets (two packets of 1 and 71 ticks), and the m4b's marks, which count packets, landed later in
    each chapter after a parted one (214 ms at chapter 2 on a 17-minute chapter). Each chapter's first packet in the
    m4b is where the summed durations of the chapters before it put the mark, within one AAC frame."""
    from folivox import outbox as outbox_mod
    from folivox.audio.assemble import aac_seconds

    monkeypatch.setattr(outbox_mod, "SPLIT_SECONDS", 4.0, raising=False)
    monkeypatch.setattr(outbox_mod, "PART_SECONDS", 1.0, raising=False)
    book = long_last_book(Section(title="Middle", blocks=[Block(BlockKind.PARAGRAPH, p) for p in LONG[:30]]))
    out = render(book, options(tmp_path), Events())

    folder = outbox / "Ann Writer - The Book"
    files = [folder / c["file"] for c in book_json(folder)["chapters"]]
    seconds = [aac_seconds(f) for f in files]
    sr = 24000
    marks, pts = m4b_timeline(out)
    assert len(marks) == 3
    first, start = 0, 0.0
    for n, (mark, s) in enumerate(zip(marks, seconds, strict=True)):
        assert abs(mark - start) < 0.002, n  # the mark is the summed durations (ms rounding)
        assert abs(pts[first] - mark) <= 1024 / sr, (n, pts[first], mark)  # and the timeline agrees
        first += round(s * sr / 1024)
        start += s
    # the parted last chapter's own timeline is as long as its packets, less the first part's priming
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=duration",
                            "-of", "csv=p=0", str(files[-1])], capture_output=True, text=True, check=True)
    assert abs(float(probe.stdout) - seconds[-1]) <= 1024 / sr


def test_only_the_last_chapter_is_encoded_in_parts(tmp_path, outbox, monkeypatch):
    """Review L4 (2026-12-06): a chapter before the last is encoded on the finisher thread while the next one is read,
    where parts save nothing and up to four ffmpeg processes compete with the reader (Drama 3 runs 36 expert layers on
    the CPU). Only a chapter finished once nothing is left to read is encoded in parts."""
    from folivox import outbox as outbox_mod

    monkeypatch.setattr(outbox_mod, "SPLIT_SECONDS", 4.0, raising=False)
    monkeypatch.setattr(outbox_mod, "PART_SECONDS", 1.0, raising=False)
    calls, encoded = [], threading.Event()
    real = outbox_mod.run

    def run(args, *a, **k):
        calls.append(args)
        out = real(args, *a, **k)
        if "aac" in args:
            encoded.set()
        return out

    class Reading(Events):
        """Chapter 2 is read only once chapter 1 is encoded, so chapter 1 is encoded while there is more to read."""

        def chunk_started(self, chunk):
            if chunk.chapter == 1:
                encoded.wait(20)

    monkeypatch.setattr(outbox_mod, "run", run)
    book = long_last_book()
    book.sections[0] = Section(title="One", blocks=[Block(BlockKind.PARAGRAPH, p) for p in LONG[:30]])
    render(book, options(tmp_path), Reading())
    aac = [c for c in calls if "aac" in c]
    parted = {c[c.index("-i") + 1] for c in aac if any("atrim" in a for a in c)}
    whole = [c[c.index("-i") + 1] for c in aac if not any("atrim" in a for a in c)]
    assert len(parted) == 1 and len(whole) == 1  # the first chapter in one go, the last in parts
    assert whole[0] != next(iter(parted))


@pytest.mark.parametrize("pauses", [False, True])
def test_a_long_chapter_with_no_pause_near_a_cut_is_encoded_in_one_go(tmp_path, monkeypatch, pauses):
    """Review L5 (2026-12-06): a cut puts a part's priming and padding (50-85 ms) where it falls. Where no pause comes
    within reach of an even split (music, ambience, one long fragment), the quietest 20 ms is still sound, and the gap
    would be heard: such a chapter is encoded in one go. With a pause near each split it is still parted."""
    import soundfile as sf

    from folivox import outbox as outbox_mod
    from folivox.audio.assemble import ChapterAudio

    monkeypatch.setattr(outbox_mod, "SPLIT_SECONDS", 4.0, raising=False)
    monkeypatch.setattr(outbox_mod, "PART_SECONDS", 2.0, raising=False)
    sr = 24000
    audio = (0.3 * np.sin(np.arange(8 * sr) * 2 * np.pi * 220 / sr)).astype(np.float32)
    if pauses:
        for k in (1, 2, 3):
            audio[k * 2 * sr - sr // 10: k * 2 * sr + sr // 10] = 0.0
    path = tmp_path / "chapter.flac"
    sf.write(str(path), audio, sr, subtype="PCM_16")
    joined = outbox_mod.aac_parts(ChapterAudio("One", path, 8.0), tmp_path, "64k")
    assert (joined is not None) is pauses


def test_every_aac_encode_takes_its_settings_from_one_place(tmp_path, outbox, monkeypatch):
    """Review L6 (2026-12-06): the AAC encoder's settings were written out three times (the outbox's chapter, its
    parts, the m4b without the outbox's streams). They come from assemble.aac_codec, so the three stay in step."""
    from folivox import outbox as outbox_mod
    from folivox.audio import assemble

    monkeypatch.setattr(outbox_mod, "SPLIT_SECONDS", 4.0, raising=False)
    monkeypatch.setattr(outbox_mod, "PART_SECONDS", 1.0, raising=False)
    real_codec = getattr(assemble, "aac_codec", lambda bitrate: ["-c:a", "aac", "-b:a", bitrate, "-ac", "1"])
    monkeypatch.setattr(assemble, "aac_codec", lambda bitrate: [*real_codec(bitrate), "-aac_coder", "twoloop"],
                        raising=False)  # on a base without it, this fails on the encodes, not here
    calls = []
    for mod in (outbox_mod, assemble):
        real = mod.run
        monkeypatch.setattr(mod, "run", lambda args, *a, _real=real, **k: (calls.append(args), _real(args, *a, **k))[1])
    out = render(long_last_book(), options(tmp_path), Events())
    folder = outbox / "Ann Writer - The Book"
    flac = tmp_path / "work"
    chapters = sorted(flac.rglob("chapters/*.flac"))
    assemble.write_m4b([assemble.ChapterAudio("One", chapters[0], 1.0)], tmp_path / "again.m4b",
                       assemble.BookMeta(title="T", author="A"))
    aac = [c for c in calls if "aac" in c]
    parted = [c for c in aac if any("atrim" in a for a in c)]
    assert parted and len(aac) > len(parted)  # chapters' parts, and the m4b's own encode
    assert all("-aac_coder" in c for c in aac)
    assert out.exists() and (folder / "book.json").exists()


def test_a_short_chapter_is_encoded_in_one_go(tmp_path, outbox, monkeypatch):
    from folivox import outbox as outbox_mod

    calls = []
    real = outbox_mod.run
    monkeypatch.setattr(outbox_mod, "run", lambda args, *a, **k: (calls.append(args), real(args, *a, **k))[1])
    render(make_book(), options(tmp_path), Events())
    assert sum("aac" in c for c in calls) == 2  # one encode per chapter
    assert not any("concat" in c for c in calls)


def test_fish_chapters_carry_the_attribution(tmp_path, outbox, local_fish):
    from folivox.tts.licences import ATTRIBUTION

    render(make_book(), options(tmp_path, "fish-drama3"))
    folder = outbox / "Ann Writer - The Book"
    for c in book_json(folder)["chapters"]:
        comment = tags(folder / c["file"])["comment"]
        assert comment.startswith("A short book.") and comment.endswith(ATTRIBUTION)


def test_rerendered_chapter_keeps_its_file_name(tmp_path, outbox):
    folder = outbox / "Ann Writer - The Book"
    render(make_book(), options(tmp_path))
    before = book_json(folder)["chapters"]
    unchanged = (folder / SECOND).stat().st_mtime_ns

    render(make_book(ONE, "A new paragraph was added.", "And another one, to make it longer."), options(tmp_path))
    after = book_json(folder)
    assert sorted(os.listdir(folder)) == [FIRST, SECOND, "book.json"]
    assert after["done"] is True and [c["file"] for c in after["chapters"]] == [FIRST, SECOND]
    assert after["chapters"][0]["duration"] > before[0]["duration"] + 0.5
    assert abs(tags(folder / FIRST)["duration"] - after["chapters"][0]["duration"]) < 0.2
    assert after["chapters"][1] == before[1]
    assert (folder / SECOND).stat().st_mtime_ns == unchanged  # nothing to deliver again


def test_cancelled_render_leaves_the_book_not_done(tmp_path, outbox):
    folder = outbox / "Ann Writer - The Book"
    with pytest.raises(Cancelled):
        render(make_book(), options(tmp_path), Watch(folder, stop=True))
    left = book_json(folder)
    assert left["done"] is False and [c["file"] for c in left["chapters"]] == [FIRST]
    assert sorted(os.listdir(folder)) == [FIRST, "book.json"]


def test_rendering_again_marks_a_done_book_not_done_until_it_ends(tmp_path, outbox):
    folder = outbox / "Ann Writer - The Book"
    render(make_book(), options(tmp_path))
    with pytest.raises(Cancelled):
        render(make_book(ONE, "A new paragraph."), options(tmp_path), Watch(folder, stop=True))
    assert book_json(folder)["done"] is False


def test_nothing_is_written_without_the_setting(tmp_path, monkeypatch):
    monkeypatch.delenv("FOLIVOX_CHAPTER_OUTBOX", raising=False)
    out = render(make_book(), options(tmp_path))
    assert out.exists()
    written = {p.name for p in tmp_path.rglob("*")}
    assert ".chapters" not in written and "book.json" not in written
    assert not any(name.endswith(".m4a") for name in written)


def test_a_section_with_nothing_to_read_is_not_a_chapter(tmp_path, outbox):
    book = make_book()
    book.sections.insert(1, Section(title="Part Two"))  # a heading only, and headings are not read
    render(book, options(tmp_path, chunk=ChunkOptions(speak_headings=False)))
    folder = outbox / "Ann Writer - The Book"
    done = book_json(folder)
    assert done["done"] is True and done["chapter_count"] == 2
    assert [(c["n"], c["title"], c["file"]) for c in done["chapters"]] == [(1, "One: the start", FIRST),
                                                                           (2, "Two", SECOND)]
    assert sorted(os.listdir(folder)) == [FIRST, SECOND, "book.json"]
    assert [tags(folder / name)["track"] for name in (FIRST, SECOND)] == ["1/2", "2/2"]


class Count(Events):
    def __init__(self):
        self.done = 0

    def chunk_done(self, chunk, take, attempts):
        self.done += 1


def test_without_the_setting_a_bad_cover_fails_at_assembly_as_upstream(tmp_path, monkeypatch):
    monkeypatch.delenv("FOLIVOX_CHAPTER_OUTBOX", raising=False)
    count = Count()
    with pytest.raises(FileNotFoundError):
        render(make_book(), options(tmp_path, cover=tmp_path / "gone.jpg"), count)
    assert count.done  # the whole book was read first, and its chapters built: assembly is where it stops
    assert sorted(p.name for p in (tmp_path / "work" / "chapters").iterdir()) == ["001.flac", "002.flac"]


class Warnings(Events):
    def __init__(self):
        self.seen = []

    def warning(self, message):
        self.seen.append(message)


def test_a_chapter_that_cannot_be_written_is_a_warning_and_the_render_goes_on(tmp_path, outbox, monkeypatch):
    from folivox import outbox as box

    encode = box.run

    def disk_full_for_chapter_two(args):
        if Path(args[-1]).name == f".{SECOND}.part":
            raise RuntimeError("ffmpeg failed (the disk may be full):\nNo space left on device")
        encode(args)

    monkeypatch.setattr(box, "run", disk_full_for_chapter_two)
    events = Warnings()
    out = render(make_book(), options(tmp_path), events)
    assert out.exists()  # the m4b is still made
    folder = outbox / "Ann Writer - The Book"
    done = book_json(folder)
    assert done["done"] is True and done["chapter_count"] == 2  # done, with 1 of 2 chapters written
    assert [c["file"] for c in done["chapters"]] == [FIRST]
    assert sorted(os.listdir(folder)) == [FIRST, "book.json"]  # nor any half-written file
    assert any(w.startswith("Chapter 2 (Two) was not written for delivery") and w.endswith("No space left on device")
               for w in events.seen), events.seen


class Snapshot(Warnings):
    """Also notes what the outbox holds when each warning is given."""

    def __init__(self, folder):
        super().__init__()
        self.folder, self.held = folder, []

    def warning(self, message):
        super().warning(message)
        self.held.append((book_json(self.folder), sorted(os.listdir(self.folder))))


def test_a_retake_that_cannot_be_written_takes_the_old_chapter_out_of_delivery(tmp_path, outbox, monkeypatch):
    """The chapter changed, so the file already written is the old recording: it goes, with its book.json entry, so a
    delivery service sees the book done with 1 of 2 chapters and says so, rather than delivering the old audio."""
    from folivox import outbox as box

    folder = outbox / "Ann Writer - The Book"
    render(make_book(), options(tmp_path))
    assert [c["file"] for c in book_json(folder)["chapters"]] == [FIRST, SECOND]
    encode = box.run

    def disk_full_for_chapter_one(args):
        if Path(args[-1]).name == f".{FIRST}.part":
            raise RuntimeError("ffmpeg failed (the disk may be full):\nNo space left on device")
        encode(args)

    monkeypatch.setattr(box, "run", disk_full_for_chapter_one)
    events = Snapshot(folder)
    out = render(make_book(ONE, "A new paragraph was added."), options(tmp_path), events)
    assert out.exists()  # the render goes on, and the m4b holds the new chapter 1
    warned = [w for w in events.seen if w.startswith("Chapter 1 (One: the start) was not written for delivery")]
    assert warned and warned[0].endswith("No space left on device"), events.seen
    # When the warning is given the old chapter 1 is gone from both book.json and the folder.
    listed, files = events.held[events.seen.index(warned[0])]
    assert [c["file"] for c in listed["chapters"]] == [SECOND] and listed["done"] is False
    assert files == [SECOND, "book.json"]
    done = book_json(folder)
    assert done["done"] is True and done["chapter_count"] == 2  # done, with 1 of 2 chapters written
    assert [c["file"] for c in done["chapters"]] == [SECOND]
    assert sorted(os.listdir(folder)) == [SECOND, "book.json"]

    monkeypatch.setattr(box, "run", encode)  # the next render writes it again
    render(make_book(ONE, "A new paragraph was added."), options(tmp_path))
    assert [c["file"] for c in book_json(folder)["chapters"]] == [FIRST, SECOND]


def test_outbox_off_writes_nothing(tmp_path, outbox):
    out = render(make_book(), options(tmp_path, outbox=False))  # a guest's book, kept for download only
    assert out.exists()
    assert not outbox.exists()


def test_a_preview_is_not_a_book(tmp_path, outbox):
    render(make_book(), options(tmp_path, preview=200))
    assert not outbox.exists()


def decoded(path):
    """The samples a player gets from a file: every packet decoded, as float32."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(out, "<f4")


def packets(path):
    """The AAC packets of a file, as stored."""
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a", "-c", "copy", "-f", "data", "-"],
                          capture_output=True, check=True).stdout


def chapter_starts(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(path)], capture_output=True,
                         text=True, check=True).stdout
    return [float(c["start_time"]) for c in json.loads(out)["chapters"]]


def test_the_m4b_is_the_outbox_chapters_joined_not_a_second_encode(tmp_path, outbox, monkeypatch):
    from folivox import outbox as box
    from folivox.audio import assemble

    aac_seconds = assemble.aac_seconds
    encodes = []
    for module in (assemble, box):
        real = module.run
        monkeypatch.setattr(module, "run", lambda args, real=real, **kw: (
            encodes.append(args[-1]) if "aac" in args else None, real(args, **kw))[1])
    out = render(make_book(), options(tmp_path))
    folder = outbox / "Ann Writer - The Book"
    assert [os.path.basename(p) for p in encodes] == [f".{FIRST}.part", f".{SECOND}.part"]  # each chapter once
    # the book holds the delivered chapters' packets as they are, and its marks fall where chapter 2's packets begin
    assert packets(out) == packets(folder / FIRST) + packets(folder / SECOND)
    first = aac_seconds(folder / FIRST)
    assert first > decoded(folder / FIRST).size / 24000  # its priming packet plays too: a copy has no edit list
    assert chapter_starts(out) == pytest.approx([0.0, first], abs=1e-3)
    assert decoded(out).size / 24000 == pytest.approx(first + aac_seconds(folder / SECOND), abs=1e-6)
    assert tags(out)["title"] == "The Book"


def test_without_every_chapter_in_the_outbox_the_m4b_is_encoded_from_the_chapters(tmp_path, outbox, monkeypatch):
    from folivox import outbox as box

    encode = box.run

    def disk_full_for_chapter_two(args):
        if Path(args[-1]).name == f".{SECOND}.part":
            raise RuntimeError("ffmpeg failed (the disk may be full):\nNo space left on device")
        encode(args)

    monkeypatch.setattr(box, "run", disk_full_for_chapter_two)
    out = render(make_book(), options(tmp_path))
    flac = [decoded(tmp_path / "work" / "chapters" / f"00{n}.flac") for n in (1, 2)]
    assert abs(len(decoded(out)) - sum(map(len, flac))) < 2048  # one encode of both chapters, not chapter 1's copy
    assert chapter_starts(out) == pytest.approx([0.0, len(flac[0]) / 24000], abs=1e-3)


class Slow(Tone):
    """Notes the moment each fragment is read, so a test can see that chapter 2 was read while chapter 1 was built."""

    def __init__(self, log):
        super().__init__()
        self.log = log

    def synthesize_audio(self, text, voice, seed, speed):
        self.log.append(("read", text, threading.current_thread().name, time.monotonic()))
        return super().synthesize_audio(text, voice, seed, speed)


def test_chapter_two_is_read_while_chapter_one_is_built(tmp_path, outbox, monkeypatch):
    log = []
    monkeypatch.setattr(pipeline, "load_engine", lambda opts, events: Slow(log))
    real = pipeline.build_chapter

    def slow_build(parts, out, sample_rate, lead_in=0.3):
        log.append(("build", out.name, threading.current_thread().name, time.monotonic()))
        if out.name == "001.flac":
            time.sleep(1.0)  # an ffmpeg loudness pass that takes a while
        return real(parts, out, sample_rate, lead_in)

    monkeypatch.setattr(pipeline, "build_chapter", slow_build)
    render(make_book(), options(tmp_path))
    build_one = next(e for e in log if e[:2] == ("build", "001.flac"))
    read_two = next(e for e in log if e[0] == "read" and e[1] == TWO)
    assert build_one[2] != threading.main_thread().name  # not on the render thread
    assert read_two[3] - build_one[3] < 0.5  # chapter 2 did not wait for chapter 1's second of building
    assert [c["file"] for c in book_json(outbox / "Ann Writer - The Book")["chapters"]] == [FIRST, SECOND]


def test_a_chapter_that_fails_to_build_still_fails_the_render(tmp_path, outbox, monkeypatch):
    def broken(parts, out, sample_rate, lead_in=0.3):
        raise RuntimeError("ffmpeg failed:\nInvalid data found when processing input")

    monkeypatch.setattr(pipeline, "build_chapter", broken)
    with pytest.raises(RuntimeError, match="Invalid data"):
        render(make_book(), options(tmp_path))
    assert not (tmp_path / "audiobooks" / "Ann Writer - The Book.m4b").exists()


class Stages(Events):
    def __init__(self):
        self.seen = []

    def stage(self, name, detail=""):
        self.seen.append((name, threading.current_thread().name))


def test_a_chapter_built_on_the_worker_reports_on_the_render_thread(tmp_path, outbox):
    events = Stages()
    render(make_book(), options(tmp_path), events)
    chapter = [t for name, t in events.seen if name == "chapter"]
    assert len(chapter) == 2 and set(chapter) == {threading.current_thread().name}


def test_the_outbox_comes_from_the_option_then_the_variable_then_config(tmp_path, monkeypatch):
    """The order --runtime / FOLIVOX_RUNTIME / [runtime] already follow: the render option, FOLIVOX_CHAPTER_OUTBOX
    (Docker), then [output] chapter_outbox in config.toml; none of them, no outbox."""
    monkeypatch.delenv("FOLIVOX_CHAPTER_OUTBOX", raising=False)
    assert config.chapter_outbox() is None
    (tmp_path / "config.toml").write_text('[output]\nchapter_outbox = "~/from-config"\n', encoding="utf-8")
    config.load.cache_clear()
    assert config.chapter_outbox() == Path("~/from-config").expanduser()
    monkeypatch.setenv("FOLIVOX_CHAPTER_OUTBOX", str(tmp_path / "from-env"))
    assert config.chapter_outbox() == tmp_path / "from-env"
    assert config.chapter_outbox(tmp_path / "from-cli") == tmp_path / "from-cli"


def test_a_config_setting_alone_writes_the_chapters(tmp_path, monkeypatch):
    monkeypatch.delenv("FOLIVOX_CHAPTER_OUTBOX", raising=False)
    box = tmp_path / "box"
    (tmp_path / "config.toml").write_text(f'[output]\nchapter_outbox = "{box.as_posix()}"\n', encoding="utf-8")
    config.load.cache_clear()
    render(make_book(), options(tmp_path), Events())
    assert sorted(os.listdir(box / "Ann Writer - The Book")) == [FIRST, SECOND, "book.json"]


def test_the_render_option_wins_over_the_variable(tmp_path, outbox):
    mine = tmp_path / "mine"
    render(make_book(), options(tmp_path, chapter_outbox=mine), Events())
    assert sorted(os.listdir(mine / "Ann Writer - The Book")) == [FIRST, SECOND, "book.json"]
    assert not outbox.exists()
