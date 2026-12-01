"""A reader's clip changes (a fix from the clip check is accepted): rendering the book again makes new takes.

A take's key holds the voice's identity (journal.chunk_key). That identity must be the recording and its transcript,
not the catalog id the voice keeps when its clip or transcript is replaced, or a re-render would reuse every old take.
"""
import shutil
import wave

import numpy as np
import pytest

from folivox import config, pipeline
from folivox import voices as catalog
from folivox.book import Block, BlockKind, Book, Section
from folivox.pipeline import RenderOptions, render
from folivox.tts.base import TTSEngine

pytestmark = pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffmpeg is needed to build the audiobook")

TEXT = "Anna said hello to everyone. Then the door closed behind her."
TRANSCRIPT = "Hello there, this is how I read."


class Tone(TTSEngine):
    """A local engine that reads every fragment as half a second of tone, noting the voice it was given."""

    name = "tone"

    def __init__(self, calls):
        super().__init__()
        self.calls = calls

    def synthesize_audio(self, text, voice, seed, speed):
        self.calls.append((voice.wav.read_bytes(), voice.transcript))
        return (0.3 * np.sin(np.linspace(0, 1000, self.sample_rate // 2))).astype(np.float32), 0.0


@pytest.fixture
def calls(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("FOLIVOX_WORK_DIR", raising=False)
    monkeypatch.delenv("FOLIVOX_CHAPTER_OUTBOX", raising=False)
    monkeypatch.setattr(catalog, "user_voices_dir", lambda: tmp_path / "voices")
    config.load.cache_clear()
    seen = []
    monkeypatch.setattr(pipeline, "load_engine", lambda opts, events: Tone(seen))
    yield seen
    config.load.cache_clear()


def write_wav(path, hz, seconds=8.0, sr=16000):
    t = np.arange(int(sr * seconds)) / sr
    pcm = (3000 * np.sin(2 * np.pi * hz * t) * (1 + 0.5 * np.sin(2 * np.pi * 3 * t))).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def book():
    return Book(title="The Book", authors=["Ann Writer"], lang="en",
                sections=[Section(title="One", blocks=[Block(BlockKind.PARAGRAPH, TEXT)])])


def render_with(tmp_path, voice_id):
    v = catalog.find(voice_id)  # as the studio builds a render's options: the catalog entry's file and transcript
    render(book(), RenderOptions(output=tmp_path / "out" / "Book.m4b", tts="cosyvoice3", qa=False, voice_wav=v.path,
                                 voice_text=v.transcript, stress="none", work_dir=tmp_path / "work"))


def test_the_same_voice_reuses_its_takes(tmp_path, calls):
    catalog.add("ann", write_wav(tmp_path / "a.wav", 180), TRANSCRIPT, lang="en")
    render_with(tmp_path, "ann")
    made = len(calls)
    assert made > 0
    render_with(tmp_path, "ann")
    assert len(calls) == made  # nothing changed: every take is reused


def test_a_new_clip_under_the_same_id_makes_new_takes(tmp_path, calls):
    catalog.add("ann", write_wav(tmp_path / "a.wav", 180), TRANSCRIPT, lang="en")
    render_with(tmp_path, "ann")
    made = len(calls)
    catalog.add("ann", write_wav(tmp_path / "b.wav", 230), TRANSCRIPT, lang="en", overwrite=True)
    new = catalog.find("ann").path.read_bytes()
    render_with(tmp_path, "ann")
    assert len(calls) == 2 * made
    assert all(wav == new for wav, _ in calls[made:])


def test_a_new_transcript_for_the_same_clip_makes_new_takes(tmp_path, calls):
    catalog.add("ann", write_wav(tmp_path / "a.wav", 180), TRANSCRIPT, lang="en")
    render_with(tmp_path, "ann")
    made = len(calls)
    catalog.add("ann", write_wav(tmp_path / "a.wav", 180), "Hello there, this is how I say it.", lang="en",
                overwrite=True)
    render_with(tmp_path, "ann")
    assert len(calls) == 2 * made
    assert all(text == "Hello there, this is how I say it." for _, text in calls[made:])
