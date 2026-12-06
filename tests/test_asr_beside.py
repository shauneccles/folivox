"""Whisper loads beside the TTS server and the first fragment (2026-12-06).

In the studio's short jobs Whisper's load (4-5 s) ran before anything else and was 13-30 % of the job
(folivox-notes docs/perf/2026-12-06-folivox-python). For the native readers it now loads on its own thread while the
audio.cpp server loads and the first fragment is synthesised; the render thread waits for it only at its first use.
"""

from __future__ import annotations

import shutil
import threading
import time
import wave

import numpy as np
import pytest

from folivox import config, pipeline
from folivox import voices as catalog
from folivox.book import Block, BlockKind, Book, Section
from folivox.journal import Journal
from folivox.pipeline import Events, RenderOptions, render
from folivox.qa import asr as asr_mod
from folivox.tts.base import TTSEngine

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is needed to build the audiobook")

TEXT = "Anna said hello to everyone in the room. Then the door closed behind her."
LOAD = 0.6  # seconds a stand-in Whisper takes to load


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("FOLIVOX_WORK_DIR", raising=False)
    monkeypatch.delenv("FOLIVOX_CHAPTER_OUTBOX", raising=False)
    monkeypatch.setattr(catalog, "user_voices_dir", lambda: tmp_path / "voices")
    config.load.cache_clear()
    yield
    config.load.cache_clear()


class Clock:
    def __init__(self):
        self.marks: dict[str, float] = {}

    def mark(self, name):
        self.marks.setdefault(name, time.monotonic())


class Speaker(TTSEngine):
    """A native-like reader: the request goes out in stage 1 (prepare), as the audio.cpp readers send theirs."""

    name = "tone"

    def __init__(self, clock: Clock):
        super().__init__()
        self.clock = clock

    def synthesize_audio(self, text, voice, seed, speed):
        self.clock.mark("first_synth")
        time.sleep(0.05)
        n = int(len(text) * 0.06 * self.sample_rate)
        return (0.3 * np.sin(np.arange(n) / 5)).astype(np.float32), 0.05

    def prepare(self, text, voice, seed=0, lang=""):
        return self.synthesize_audio(text, voice, seed, 1.0)  # (audio, seconds): the take is made here

    def finish(self, prepared, voice, speed=1.0):
        return prepared, 0.0


class Listener:
    def __init__(self):
        self.calls = 0
        self.closed = False

    def transcribe(self, audio, sr, **kw):
        self.calls += 1
        return TEXT

    def transcribe_file(self, path):
        return "Hello there."

    def close(self):
        self.closed = True


class Watch(Events):
    def __init__(self):
        self.warnings: list[tuple[str, str]] = []

    def warning(self, text):
        self.warnings.append((text, threading.current_thread().name))


def write_wav(path, seconds=8.0, sr=16000):
    pcm = (3000 * np.sin(np.linspace(0, 3000, int(sr * seconds)))).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def book():
    return Book(title="The Book", authors=["Ann Writer"], lang="en",
                sections=[Section(title="One", blocks=[Block(BlockKind.PARAGRAPH, TEXT)])])


@pytest.fixture
def stage(tmp_path, monkeypatch):
    """A render on a stand-in native reader and a stand-in Whisper that takes LOAD seconds to load."""
    clock, listener = Clock(), Listener()
    state = {"fail": None}

    def create(*a, **k):
        clock.mark("asr_start")
        time.sleep(LOAD)
        clock.mark("asr_end")
        if state["fail"]:
            raise RuntimeError(state["fail"])
        return listener

    def engine(opts, events):
        clock.mark("engine")
        return Speaker(clock)

    monkeypatch.setattr(pipeline, "load_engine", engine)
    monkeypatch.setattr(asr_mod.ASR_PROVIDERS, "create", create)
    # raising=False: on a base without it these tests fail on what the render does, not at setup (review L7)
    monkeypatch.setattr(pipeline, "_whisper_beside", lambda opts: True, raising=False)
    opts = RenderOptions(output=tmp_path / "out" / "The Book.m4b", tts="cosyvoice3", qa=True, max_takes=2,
                         voice_wav=write_wav(tmp_path / "main.wav"), voice_text="Hello there.", stress="none",
                         work_dir=tmp_path / "work")
    return opts, clock, listener, state


def _load_threads():
    return [t for t in threading.enumerate() if t.name.startswith("folivox-asr-load") and t.is_alive()]


@needs_ffmpeg
def test_the_first_fragment_is_requested_while_whisper_loads(stage):
    opts, clock, listener, _ = stage
    render(book(), opts, Watch())
    assert clock.marks["first_synth"] < clock.marks["asr_end"]  # the request did not wait for Whisper
    assert clock.marks["engine"] < clock.marks["asr_end"]
    assert listener.calls >= 1  # and every take was still checked
    takes = Journal(opts.work_dir).runs()[0]["timings"]
    assert "asr_wait" in takes["stages"]  # what the render thread waited for Whisper, on its own


@needs_ffmpeg
def test_a_whisper_that_fails_to_load_is_said_so_and_the_render_goes_on_unchecked(stage):
    opts, clock, listener, state = stage
    state["fail"] = "no weights"
    watch = Watch()
    out = render(book(), opts, watch)
    assert out.exists()
    said = [w for w in watch.warnings if w[0].startswith("Speech recognition could not be loaded")]
    assert said == [("Speech recognition could not be loaded (no weights); rendering without the quality check",
                     threading.current_thread().name)]  # said on the render thread, as before
    assert clock.marks["first_synth"] < clock.marks["asr_end"]
    assert listener.calls == 0
    j = Journal(opts.work_dir)
    assert all(j.take(c.key).score is None for c in j.chunks())


@needs_ffmpeg
def test_a_voice_without_a_transcript_waits_for_whisper_and_is_transcribed(stage):
    opts, clock, listener, _ = stage
    opts.voice_text = None
    render(book(), opts, Watch())
    assert clock.marks["engine"] > clock.marks["asr_end"]  # the voice needed Whisper before anything else


def test_a_voice_without_a_transcript_and_no_whisper_is_refused_as_before(stage):
    from folivox.tts.voice import VoiceError

    opts, clock, listener, state = stage
    opts.voice_text = None
    state["fail"] = "no weights"
    with pytest.raises(VoiceError, match="A transcript of the voice sample is needed"):
        render(book(), opts, Watch())
    assert _load_threads() == []


class Stop(Watch):
    def cancelled(self):
        return True


@pytest.mark.parametrize("end", ["error", "stop", "ctrl-c"])
def test_a_render_that_ends_before_whisper_has_loaded_does_not_wait_for_it(stage, monkeypatch, end):
    """Review L2 (2026-12-06): a render that fails, is stopped, or gets Ctrl-C while Whisper still loads (the first
    run downloads 1.6 GB) ends at once, as it did when Whisper loaded on the render thread. The load goes on to its end
    on its own thread and the model it made is unloaded there."""
    opts, clock, listener, _ = stage
    release = threading.Event()

    def slow(*a, **k):
        release.wait(10)  # a download that has not finished
        return listener

    monkeypatch.setattr(asr_mod.ASR_PROVIDERS, "create", slow)
    if end != "stop":
        def broken(opts, events):
            raise RuntimeError("the server would not start") if end == "error" else KeyboardInterrupt

        monkeypatch.setattr(pipeline, "load_engine", broken)
    t0 = time.monotonic()
    with pytest.raises((RuntimeError, KeyboardInterrupt, pipeline.Cancelled)):
        render(book(), opts, Stop() if end == "stop" else Watch())
    assert time.monotonic() - t0 < 3
    assert not listener.closed
    release.set()
    for t in _load_threads():
        t.join(5)
    assert _load_threads() == [] and listener.closed  # the model it loaded meanwhile is unloaded


@needs_ffmpeg
def test_a_reader_in_this_process_gets_whisper_first_as_before(stage, monkeypatch):
    """PyTorch and MLX readers load in this process: Whisper loads before them, as before (one CUDA context at a time,
    and ctranslate2's cuDNN pinned before torch's)."""
    opts, clock, listener, _ = stage
    monkeypatch.setattr(pipeline, "_whisper_beside", lambda opts: False)
    render(book(), opts, Watch())
    assert clock.marks["asr_end"] < clock.marks["engine"]


@pytest.mark.parametrize("tts, runtime, beside", [("voxcpm2", "", True), ("cosyvoice3", "native", True),
                                                  ("cosyvoice3", "torch", False), ("openai", "", False)])
def test_whisper_loads_beside_the_native_readers_only(tts, runtime, beside, tmp_path):
    from folivox.pipeline import _whisper_beside

    opts = RenderOptions(output=tmp_path / "b.m4b", tts=tts, runtime=runtime)
    assert _whisper_beside(opts) is beside


def test_whisper_loads_beside_a_native_fish_build_only(tmp_path, monkeypatch):
    from folivox.pipeline import _whisper_beside
    from folivox.tts import builds

    class B:
        backend = "native"

    monkeypatch.setattr(builds, "build_for", lambda *a, **k: B())
    assert _whisper_beside(RenderOptions(output=tmp_path / "b.m4b", tts="fish-drama3")) is True
    B.backend = "mlx"
    assert _whisper_beside(RenderOptions(output=tmp_path / "b.m4b", tts="fish-drama3")) is False


def test_drama3_sizing_waits_for_a_whisper_still_loading(monkeypatch):
    """Drama 3 is sized from the card's free memory plus what this process's Whisper took of it. Read while Whisper is
    half loaded, the free memory would count the half that is already on the card as taken by someone else."""
    from folivox.tts import native_setup

    monkeypatch.setattr(native_setup, "nvidia_free_gb", lambda device=None: 10.0)
    monkeypatch.setattr(asr_mod, "card_held_mib", lambda: 1024.0)
    release, done = threading.Event(), threading.Event()
    loading = asr_mod.Loading(lambda: release.wait(5) and Listener())
    got = []
    t = threading.Thread(target=lambda: (got.append(native_setup.drama3_budget_gb(12.0)), done.set()))
    t.start()
    assert not done.wait(0.3)  # waits for the load in flight
    release.set()
    assert done.wait(5)
    t.join()
    assert got == [11.0]
    assert loading.result() is not None


def test_drama3_sizing_does_not_wait_when_free_memory_cannot_be_read(monkeypatch):
    """In the studio's container NVML reports no free memory: the sizing is the card less DRAMA3_OTHERS_GB, with
    nothing of Whisper's to wait for, so the overlap is kept there."""
    from folivox.tts import native_setup

    monkeypatch.setattr(native_setup, "nvidia_free_gb", lambda device=None: None)
    release = threading.Event()
    loading = asr_mod.Loading(lambda: release.wait(5) and Listener())
    try:
        t0 = time.monotonic()
        assert native_setup.drama3_budget_gb(12.0) == 12.0 - native_setup.DRAMA3_OTHERS_GB
        assert time.monotonic() - t0 < 0.2
    finally:
        release.set()
        loading.result()


def test_a_load_that_fails_raises_its_own_error_when_asked():
    def boom():
        raise RuntimeError("no weights")

    loading = asr_mod.Loading(boom)
    with pytest.raises(RuntimeError, match="no weights"):
        loading.result()
    assert not asr_mod.loading()


def test_whisper_counts_at_most_its_own_peak_when_the_card_fills_beside_its_load(monkeypatch):
    """Review L1 (2026-12-06): Whisper's share of the card is the drop in free memory across its load, and beside a
    server starting that drop is the server's too. What it counts is capped at Whisper's measured transcribing peak
    for its compute type (qa.phonemes.WHISPER_PEAK_MIB), so a Drama 3 sized after it never counts the server twice."""
    import contextlib
    import sys
    import types

    from folivox import gpu
    from folivox.qa.phonemes import WHISPER_PEAK_MIB
    from folivox.tts import native_setup, weights

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=lambda *a, **k: object()))
    monkeypatch.setattr(gpu, "pin_cudnn", lambda: None)
    monkeypatch.setattr(weights, "watch_repo", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(weights, "with_retries", lambda fn, what: fn())
    free = iter([10.0, 4.0])  # the card lost 6 GiB while Whisper loaded: a server started beside it
    monkeypatch.setattr(native_setup, "nvidia_free_gb", lambda device=None: next(free))
    model = asr_mod.FasterWhisper("en", device="cuda", compute_type="int8_float16")
    try:
        assert model.card_mib == WHISPER_PEAK_MIB["int8_float16"]
    finally:
        asr_mod._ON_CARD.discard(model)


def test_whisper_on_the_card_reports_its_transcribing_peak_not_its_load(monkeypatch):
    """The Drama 3 look-ahead waits for the check when the card has less free than this (fish._room_for_check,
    2026-12-06): Whisper's transcribing peak for its compute type, whatever the load took; 0 once none is on a card."""
    import contextlib
    import sys
    import types

    from folivox import gpu
    from folivox.qa.phonemes import WHISPER_PEAK_MIB
    from folivox.tts import native_setup, weights

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=lambda *a, **k: object()))
    monkeypatch.setattr(gpu, "pin_cudnn", lambda: None)
    monkeypatch.setattr(weights, "watch_repo", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(weights, "with_retries", lambda fn, what: fn())
    free = iter([10.0, 9.5])  # the load took 512 MiB
    monkeypatch.setattr(native_setup, "nvidia_free_gb", lambda device=None: next(free))
    model = asr_mod.FasterWhisper("en", device="cuda", compute_type="float16")
    try:
        assert model.card_mib == 512 and asr_mod.card_peak_mib() == WHISPER_PEAK_MIB["float16"]
    finally:
        asr_mod._ON_CARD.discard(model)
    assert asr_mod.card_peak_mib() == 0


def test_a_whisper_loading_beside_does_not_report_its_download_to_the_render(monkeypatch):
    """Review L3 (2026-12-06): the render thread reports the reader's download (weights.reporting(events.download))
    while Whisper may load beside it. Whisper's own download stays unreported, as it was when it loaded before that
    block: its progress would come from the load's threads, where the render's events must not be called."""
    from folivox.tts import weights

    monkeypatch.setattr(weights, "_claim_repo", lambda repo: None)
    monkeypatch.setattr(weights, "_repo_total", lambda repo: 100)
    monkeypatch.setattr(weights, "_cache_bytes", lambda repo: 50)
    calls = []

    def create():
        with weights.watch_repo("Speech recognition model", "org/whisper"):
            time.sleep(0.05)
        return Listener()

    with weights.reporting(lambda *a: calls.append(threading.current_thread().name)):
        load = asr_mod.Loading(create)
        load.wait()
        with weights.watch_repo("Reader", "org/reader"):  # the render thread's own download is still reported
            pass
    assert load.result() is not None
    assert calls and set(calls) <= {threading.current_thread().name, "folivox-download-watch"}
    assert "folivox-asr-load" not in calls and len(calls) <= 2
