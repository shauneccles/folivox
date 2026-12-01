"""The reference clip check: a report beside the voice, proposals that change nothing until the reader accepts them."""
from __future__ import annotations

import json

import numpy as np
import pytest

sf = pytest.importorskip("soundfile")
pytest.importorskip("scipy")

from folivox import voices as catalog  # noqa: E402
from folivox.voices import PACKAGE_DIR, check  # noqa: E402
from folivox.voices.degrade import add_noise  # noqa: E402
from folivox.voices.design import MAX_SECONDS, MIN_SECONDS  # noqa: E402

SPEECH = next(v for v in catalog.bundled() if v.id == "en-ben-tucker")
NO_ASR = object()  # run() without a transcriber


class ASR:
    """Hears whatever it is told to, and notes how long each piece it was given was."""

    def __init__(self, text=None):
        self.text, self.heard = text, []

    def transcribe(self, audio, sr, prompt=None, language=None):
        self.heard.append(len(audio) / sr)
        return SPEECH.transcript if self.text is None else self.text


class Embedder:
    """A stand-in speaker model: the clip's spectrum in 32 bands."""

    def embed(self, audio, sr):
        spec = np.abs(np.fft.rfft(np.asarray(audio, np.float64)[: sr * 4], 4096)) + 1e-9
        v = np.log(np.array([b.mean() for b in np.array_split(spec, 32)]))
        return v / np.linalg.norm(v)


def speak(text, wav, transcript, lang):
    """A stand-in reader: says anything as the first 3 s of the clip it was given."""
    x, sr = sf.read(str(wav), dtype="float32")
    return x[: 3 * sr], sr


@pytest.fixture(autouse=True)
def voices(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "user_voices_dir", lambda: tmp_path / "voices")


@pytest.fixture(scope="module")
def speech():
    x, sr = sf.read(str(PACKAGE_DIR / "en-ben-tucker.flac"), dtype="float32", always_2d=True)
    return x.mean(axis=1), sr


def voice_of(tmp_path, audio, sr, **kw):
    path = tmp_path / "upload.wav"
    sf.write(str(path), audio, sr)
    return catalog.add("ann", path, SPEECH.transcript, lang="en", **kw)


def run(entry, asr=None, **kw):
    kw = {"speak": speak, "embedder": Embedder(), "engine_range": (6.0, 15.0), **kw}
    return check.run(entry, asr=None if asr is NO_ASR else asr or ASR(), **kw)


def test_a_clean_voice_has_no_proposals(tmp_path, speech):
    v = voice_of(tmp_path, *speech)
    report = run(v)
    assert report.proposals == []
    assert report.lights()["transcript"] == "green" and report.lights()["likeness"] != "unknown"
    assert json.loads((v.path.parent / "check.json").read_text(encoding="utf-8"))["stamp"] == check.stamp_of(v)
    assert sorted(p.name for p in (v.path.parent / "check").iterdir()) == ["now-0.flac", "now-1.flac"]  # two lines
    assert check.load(v).to_json() == report.to_json()


def test_a_wrong_word_proposes_what_was_heard(tmp_path, speech):
    v = voice_of(tmp_path, *speech)
    heard = SPEECH.transcript.replace("good", "great", 1) if "good" in SPEECH.transcript else "Something else entirely."
    report = run(v, ASR(heard))
    [p] = report.proposals
    assert p.kind == "transcript" and p.transcript == heard and p.state == "open"
    assert p.render is not None and (v.path.parent / "check" / p.render).is_file()
    assert report.lights()["transcript"] == "red"
    assert catalog.find("ann").transcript == SPEECH.transcript  # nothing changes until the reader accepts


def test_accepting_the_transcript_changes_it_and_its_stamp(tmp_path, speech):
    v = voice_of(tmp_path, *speech)
    p = run(v, ASR("Something else entirely, said slowly.")).proposals[0]
    before = check.stamp_of(v)
    after = check.accept(v, p.id)
    assert after.transcript == "Something else entirely, said slowly."
    assert (v.path.parent / "voice.txt").read_text(encoding="utf-8") == after.transcript
    assert check.stamp_of(after) != before
    assert check.load(after) is None  # the report was for the old voice


def test_dismiss_keeps_theirs(tmp_path, speech):
    v = voice_of(tmp_path, *speech)
    p = run(v, ASR("Something else entirely, said slowly.")).proposals[0]
    report = check.dismiss(v, p.id)
    assert report.proposals[0].state == "dismissed"
    assert check.load(v).proposals[0].state == "dismissed"
    assert catalog.find("ann").transcript == SPEECH.transcript
    with pytest.raises(KeyError):
        check.accept(v, p.id)


def test_a_noisy_long_recording_proposes_a_clean_window(tmp_path, speech):
    x, sr = speech
    clean = x[: 8 * sr]
    pause = np.zeros(sr, np.float32)  # a breath between the quiet take and the noisy one
    v = voice_of(tmp_path, np.concatenate([clean, pause, add_noise(x, sr, 5)]), sr, keep_source=True)
    assert (v.path.parent / "source.flac").is_file()
    asr = ASR("A part of what was said.")
    report = run(v, asr)
    [w] = [p for p in report.proposals if p.kind == "window"]
    assert MIN_SECONDS <= w.end - w.start <= MAX_SECONDS and w.end <= 8.5, (w.start, w.end)
    rank = ["green", "amber", "red", "unknown"].index
    assert w.transcript == "A part of what was said." and rank(w.sound["light"]) < rank(report.sound.light())
    assert w.sound["snr_db"] > report.sound.snr_db + 10
    after = check.accept(v, w.id)
    got, sr2 = sf.read(str(after.path), dtype="float32")
    assert abs(len(got) / sr2 - (w.end - w.start)) < 1.0
    assert after.transcript == "A part of what was said."


def test_a_long_clip_keeps_its_whole_recording_when_a_window_is_accepted(tmp_path, speech):
    x, sr = speech
    v = voice_of(tmp_path, np.concatenate([x, x]), sr)  # 26 s, longer than the reader's good range
    whole = v.path.read_bytes()
    report = run(v, ASR("A part of what was said."))
    [w] = [p for p in report.proposals if p.kind == "window"]
    check.accept(v, w.id)
    assert (v.path.parent / "source.flac").read_bytes() == whole


def test_a_good_clip_in_range_is_not_shortened(tmp_path, speech):
    x, sr = speech
    v = voice_of(tmp_path, x, sr, keep_source=True)  # 12.9 s: no longer recording is kept
    assert not (v.path.parent / "source.flac").exists()
    assert [p for p in run(v).proposals if p.kind == "window"] == []


def test_no_reader_no_embedder_still_finishes(tmp_path, speech):
    v = voice_of(tmp_path, *speech)
    report = run(v, speak=None, embedder=None)
    assert report.likeness.light == "unknown" and report.likeness.reason
    assert report.sound.light() != "unknown" and report.transcript.light == "green"


def test_a_reader_that_cannot_speak_is_a_reason_not_an_error(tmp_path, speech):
    def mute(*_):
        raise check.CannotSpeak("No reader on this computer can make a test.")

    report = run(voice_of(tmp_path, *speech), speak=mute)
    assert report.likeness.light == "unknown"
    assert report.likeness.reason == "No reader on this computer can make a test."


def test_a_changed_clip_makes_the_report_stale(tmp_path, speech):
    v = voice_of(tmp_path, *speech)
    p = run(v, ASR("Something else entirely, said slowly.")).proposals[0]
    x, sr = speech
    catalog.replace_clip("ann", x[: 7 * sr], sr, SPEECH.transcript)
    with pytest.raises(check.Stale):
        check.accept(v, p.id)


def test_words_and_sound_are_saved_before_the_test_lines(tmp_path, speech):
    v = voice_of(tmp_path, *speech)
    seen = []

    def watching(text, wav, transcript, lang):
        seen.append(check.load(catalog.find("ann")))
        return speak(text, wav, transcript, lang)

    report = run(v, speak=watching)
    early = seen[0]
    assert early is not None and not early.complete and early.likeness.pending
    assert early.lights()["transcript"] == "green" and early.sound.light() != "unknown"
    assert report.complete and not report.likeness.pending and check.load(v).complete


def test_no_transcriber_leaves_words_unchecked(tmp_path, speech):
    report = run(voice_of(tmp_path, *speech), asr=NO_ASR)
    assert report.transcript.light == "unknown" and report.transcript.reason == check.NO_TRANSCRIBER
    assert [p for p in report.proposals if p.kind == "transcript"] == []
