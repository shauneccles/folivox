"""The reference clip check: is the transcript exact, is the sound clean, does a render sound like the reader?

Design: docs/superpowers/specs/2026-12-01-reference-clip-quality-design.md. A check writes only its report
(``check.json``) and its test renders (``check/``) in the voice's folder; the clip and transcript change only when
the reader accepts a proposal (:func:`accept`). A report belongs to the clip and transcript it was made for
(:func:`stamp_of`): once either changes, :func:`load` no longer returns it and a proposal can no longer be accepted.

Proposals:
- **transcript**: Whisper heard something else than what was typed ("you typed X, we heard Y"): use what was heard.
- **window**: the reader's longer recording (source.flac, or a clip longer than voices.design.MAX_SECONDS) holds a
  6-16 s stretch that sounds cleaner, or the clip is longer than the reader's good range and a stretch sounds as
  clean. Never proposed to shorten a clean clip that is within range.

Each proposal comes with a test render of the first likeness sentence made with it (the "with" of a with/without
listen; the "without" is check/now-0.flac).
"""
from __future__ import annotations

import json
import secrets
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np

from folivox import voices as catalog
from folivox.voices import SOURCE_FILE, TARGET_SR, VoiceEntry
from folivox.voices.design import MAX_SECONDS, MIN_SECONDS
from folivox.voices.heard import Heard, compare
from folivox.voices.likeness import Likeness, cosine, judge, texts
from folivox.voices.quality import Light, Sound, measure

CHECK_VERSION = 1
LIKENESS_LINES = 2  # test lines made with the clip ("trying two test lines", about 20 s warm)
NO_TRANSCRIBER = "This studio can't listen to recordings."
CHECK_FILE = "check.json"
RENDERS = "check"
MAX_GAP_S = 1.5  # a window never spans a longer pause
WINDOWS = 3  # candidate windows transcribed and compared
_BAD = {"green": 0, "amber": 1, "red": 2, "unknown": 3}

Speak = Callable[[str, Path, str, str], tuple[np.ndarray, int]]  # (sentence, clip wav, transcript, lang) -> audio


class CannotSpeak(RuntimeError):
    """No reader can make a test render here; the message says why, in plain words."""


class Stale(RuntimeError):
    """The voice changed since it was checked."""


@dataclass
class Proposal:
    id: str
    kind: Literal["transcript", "window"]
    transcript: str
    start: float | None = None
    end: float | None = None
    clip: str | None = None  # the window's audio, a file name under check/
    render: str | None = None  # the "with" test render, a file name under check/
    sound: dict | None = None
    likeness: dict | None = None
    state: Literal["open", "accepted", "dismissed"] = "open"


@dataclass
class Report:
    stamp: str
    lang: str
    transcript: Heard
    sound: Sound
    likeness: Likeness
    renders: list[str] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)
    checked_at: float = 0.0
    version: int = CHECK_VERSION
    complete: bool = True  # False while the test lines are being made

    def lights(self) -> dict[str, Light]:
        return {"transcript": self.transcript.light, "sound": self.sound.light(), "likeness": self.likeness.light}

    def open(self) -> list[Proposal]:
        return [p for p in self.proposals if p.state == "open"]

    def to_json(self) -> dict:
        return {"version": self.version, "stamp": self.stamp, "lang": self.lang, "checked_at": self.checked_at,
                "complete": self.complete,
                "lights": self.lights(), "transcript": self.transcript.to_json(), "sound": self.sound.to_json(),
                "likeness": self.likeness.to_json(), "renders": list(self.renders),
                "proposals": [asdict(p) for p in self.proposals]}

    @classmethod
    def from_json(cls, d: dict) -> Report:
        return cls(stamp=d["stamp"], lang=d.get("lang", ""), transcript=Heard.from_json(d["transcript"]),
                   sound=Sound.from_json(d["sound"]), likeness=Likeness.from_json(d["likeness"]),
                   renders=list(d.get("renders", [])), proposals=[Proposal(**p) for p in d.get("proposals", [])],
                   checked_at=float(d.get("checked_at", 0.0)), version=int(d.get("version", 0)),
                   complete=bool(d.get("complete", True)))


# ---------------------------------------------------------------------------------------------- storage

def stamp_of(entry: VoiceEntry) -> str:
    """What the clip holds and its transcript, as a render's take key has them (tts.voice.Voice.id)."""
    from folivox.tts.voice import Voice

    return Voice(Path(entry.path), " ".join(entry.transcript.split()), 0.0).id


def folder(entry: VoiceEntry) -> Path:
    return Path(entry.path).parent


def load(entry: VoiceEntry) -> Report | None:
    """The report for the voice as it is now; None when there is none, or it was made for another clip or transcript."""
    try:
        d = json.loads((folder(entry) / CHECK_FILE).read_text(encoding="utf-8"))
        report = Report.from_json(d)
        if report.version != CHECK_VERSION or report.stamp != stamp_of(entry):
            return None
        return report
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save(entry: VoiceEntry, report: Report) -> None:
    path = folder(entry) / CHECK_FILE
    part = path.with_suffix(".json.part")
    part.write_text(json.dumps(report.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(path)


# ---------------------------------------------------------------------------------------------- the check

def _read(path: Path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return x.mean(axis=1), sr


def _write(path: Path, audio: np.ndarray, sr: int) -> None:
    import soundfile as sf

    sf.write(str(path), np.asarray(audio, np.float32), sr, format="FLAC")


def _new_id() -> str:
    return secrets.token_hex(3)


@dataclass
class _Window:
    start: float
    end: float
    audio: np.ndarray
    sound: Sound
    heard: str = ""
    warnings: list[str] = field(default_factory=list)


def _windows(audio: np.ndarray, sr: int) -> list[_Window]:
    """Stretches of 6-16 s made of whole phrases with no pause over MAX_GAP_S, best sound first, none overlapping.

    The window search's own phrases (voices/search.py) keep only speech in its 300-3400 Hz band with a clear pitch:
    built to find one voice in a film, it finds no window at all in 25 of the 64 catalog voices. A reader's upload is
    one reader already, so the phrases here are the level-based ones of the sound measures."""
    from folivox.voices.quality import _phrases, _to_16k
    from folivox.voices.search import FRAME_S, PAD, Candidate, frame_features, pick_distinct

    fr = frame_features(_to_16k(audio, sr))
    if len(fr.db) == 0:
        return []
    _, phrases = _phrases(fr.db, float(np.percentile(fr.db, 10)))
    found: list[tuple[Candidate, _Window]] = []
    for i, (a, _) in enumerate(phrases):
        for j in range(i, len(phrases)):
            if j > i and (phrases[j][0] - phrases[j - 1][1]) * FRAME_S > MAX_GAP_S:
                break
            start, end = a * FRAME_S, phrases[j][1] * FRAME_S
            if end - start > MAX_SECONDS - 2 * PAD:
                break
            if end - start < MIN_SECONDS:
                continue
            lo, hi = max(0.0, start - PAD), min(len(audio) / sr, end + PAD)
            seg = audio[int(lo * sr):int(hi * sr)]
            sound = measure(seg, sr)
            score = sound.score() + 0.01 * (hi - lo) / MAX_SECONDS  # equal sound: the longer stretch
            found.append((Candidate(lo, hi, score), _Window(lo, hi, seg, sound)))
    found.sort(key=lambda f: -f[0].score)
    keep = {id(c) for c in pick_distinct([c for c, _ in found], WINDOWS, min_gap=0.0)}
    return [w for c, w in found if id(c) in keep]


def _render(speak: Speak, text: str, clip: Path, transcript: str, lang: str, out: Path) -> tuple[np.ndarray, int]:
    audio, sr = speak(text, clip, transcript, lang)
    _write(out, audio, sr)
    return audio, sr


def run(entry: VoiceEntry, *, asr, speak: Speak | None, embedder, engine_range: tuple[float, float] = (6.0, 15.0),
        progress: Callable[[str], None] | None = None) -> Report:
    """Check a voice as it is now and save the report beside it (see the module's docstring)."""
    from folivox.tts.voice import transcript_warnings

    say = progress or (lambda _: None)
    lang, transcript = entry.lang, entry.transcript
    stamp = stamp_of(entry)
    audio, sr = _read(Path(entry.path))
    say("transcript")
    if asr is None:
        heard = Heard("", [], "unknown", NO_TRANSCRIBER)
    else:
        heard = compare(transcript, asr.transcribe(audio, sr) or "", lang)
    say("sound")
    sound = measure(audio, sr)
    rdir = folder(entry) / RENDERS
    shutil.rmtree(rdir, ignore_errors=True)
    rdir.mkdir()  # never parents: a voice removed meanwhile is not made again
    save(entry, Report(stamp, lang, heard, sound, Likeness(pending=True), checked_at=round(time.time(), 1),
                       complete=False))  # Words and Sound show while the test lines are made

    source_path = folder(entry) / SOURCE_FILE
    source = _read(source_path) if source_path.is_file() else None
    emb = None
    if embedder is not None:
        emb = {"clip": embedder.embed(audio, sr)}
        if source is not None:
            emb["source"] = embedder.embed(*source)

    def likeness_of(renders: list[tuple[np.ndarray, int]], clip_emb) -> Likeness:
        if emb is None:
            return judge(None, None, "No speaker model on this computer to compare with.")
        vecs = [embedder.embed(a, r) for a, r in renders]
        to_clip = float(np.mean([cosine(v, clip_emb) for v in vecs]))
        to_source = float(np.mean([cosine(v, emb["source"]) for v in vecs])) if "source" in emb else None
        return judge(to_clip, to_source)

    say("likeness")
    renders: list[str] = []
    reason = None
    can_speak = speak is not None
    if not can_speak:
        reason = "No reader on this computer can make a test."
    else:
        made = []
        try:
            for i, text in enumerate(texts(lang)[:LIKENESS_LINES]):
                name = f"now-{i}.flac"
                made.append(_render(speak, text, Path(entry.path), transcript, lang, rdir / name))
                renders.append(name)
        except CannotSpeak as e:
            reason, can_speak = str(e), False
    likeness = likeness_of(made, emb["clip"]) if renders and emb is not None else judge(
        None, None, reason or "No speaker model on this computer to compare with.")

    say("proposals")
    proposals: list[Proposal] = []
    if heard.light != "green" and heard.heard.strip():
        proposals.append(Proposal(_new_id(), "transcript", heard.heard))
    long_clip = sound.seconds > MAX_SECONDS
    whole = source if source is not None else ((audio, sr) if long_clip else None)
    if whole is not None:
        best = None
        for w in _windows(*whole) if asr is not None else ():
            w.heard = " ".join((asr.transcribe(w.audio, whole[1]) or "").split())
            w.warnings = transcript_warnings(w.heard, w.end - w.start, lang)
            key = (w.sound.score(), not w.warnings and bool(w.heard), w.end - w.start)
            if w.heard and (best is None or key > best[0]):
                best = (key, w)
        if best is not None:
            w = best[1]
            better = _BAD[w.sound.light()] < _BAD[sound.light()]
            too_long = sound.seconds > engine_range[1] and _BAD[w.sound.light()] <= _BAD[sound.light()]
            if better or too_long:
                pid = _new_id()
                _write(rdir / f"w-{pid}.flac", w.audio, whole[1])
                proposals.append(Proposal(pid, "window", w.heard, round(w.start, 2), round(w.end, 2),
                                          clip=f"w-{pid}.flac", sound=w.sound.to_json()))
    if can_speak:
        for p in proposals:
            clip = rdir / p.clip if p.clip else Path(entry.path)
            try:
                made = _render(speak, texts(lang)[0], clip, p.transcript, lang, rdir / f"p-{p.id}.flac")
            except CannotSpeak:
                break
            p.render = f"p-{p.id}.flac"
            if emb is not None:
                p.likeness = likeness_of([made], embedder.embed(*_read(clip))).to_json()
    report = Report(stamp, lang, heard, sound, likeness, renders, proposals, round(time.time(), 1))
    save(entry, report)
    return report


# ---------------------------------------------------------------------------------------------- the reader's answer

ALL = "all"  # every open proposal: the window when there is one (it brings its own words), else the transcript


def _open(entry: VoiceEntry, proposal_id: str) -> tuple[Report, Proposal]:
    report = load(entry)
    if report is None:
        raise Stale(entry.id)
    found = report.open()
    if proposal_id == ALL:
        found.sort(key=lambda p: p.kind != "window")
    else:
        found = [p for p in found if p.id == proposal_id]
    if not found:
        raise KeyError(proposal_id)
    return report, found[0]


def accept(entry: VoiceEntry, proposal_id: str) -> VoiceEntry:
    """Apply an open proposal (ALL: the window if one is open, else the transcript): the transcript, or the window as
    the new clip (the clip it replaces is kept as the reader's longer recording when there is none yet). The report is
    stale afterwards: check the voice again."""
    report, p = _open(entry, proposal_id)
    if p.kind == "transcript":
        return catalog.set_transcript(entry.id, p.transcript)
    clip = folder(entry) / RENDERS / str(p.clip)
    audio, sr = _read(clip)
    source = folder(entry) / SOURCE_FILE
    if not source.exists():
        shutil.copyfile(entry.path, source)
    return catalog.replace_clip(entry.id, audio, sr, p.transcript)


def dismiss(entry: VoiceEntry, proposal_id: str) -> Report:
    """Keep the reader's own: the proposal (every open one for ALL) is closed and the report says so."""
    report, p = _open(entry, proposal_id)
    for q in report.open() if proposal_id == ALL else [p]:
        q.state = "dismissed"
    save(entry, report)
    return report


assert TARGET_SR  # the stored clip's rate: replace_clip resamples a window to it
