"""Native engines send fragment N+1 to the server while the render thread checks fragment N with Whisper: the
request is stage 1 (prepare), run ahead by the pipeline's Prefetcher. Retakes, the journal and Stop work as before.
Each case runs on CosyVoice 3 (NativeReader) and on Drama 3 (FishEngine's stage 1 and _Made), which runs ahead since
2026-12-04."""

import json
import threading
import time
import zlib

import pytest

from folivox.journal import Journal
from folivox.pipeline import Cancelled, Events, RenderOptions, synthesize_pending
from folivox.text.chunk import Chunk
from folivox.tts import native
from tests.test_native import fake_engine, private  # noqa: F401 — the fake audio.cpp server and its settings

TEXTS = ["The fox saw the grapes hanging high.", "He jumped and missed them twice over.",
         "At last he walked away from the vine.", "Sour grapes, he said, and went home."]


def seed(key: str, attempt: int = 0) -> int:
    return zlib.crc32(key.encode()) + attempt * 7919


class Ears:
    """Whisper's stand-in: answers from a script (the text itself when none is left) and, while checking a take, waits
    up to ``wait`` seconds for the server to be asked for the next fragment, noting whether it was. Given
    ``prepared`` (the engine's stage 1 starts, by text: see the fixture) and ``nexts`` (the text that should be in
    flight during each check, None for none), it waits for that start instead: the render thread is inside this check,
    so only the look-ahead can have started it, whatever the timing (review T1)."""

    def __init__(self, requests, answers=(), wait=1.5, prepared=None, nexts=None):
        self.requests, self.answers, self.wait, self.heard, self.ahead = requests, list(answers), wait, 0, []
        self.prepared, self.nexts = prepared, list(nexts) if nexts is not None else None

    def transcribe(self, audio, sr, **_):
        if self.prepared is not None and self.nexts is not None:
            nxt = self.nexts.pop(0) if self.nexts else None
            self.ahead.append(nxt is not None and self.prepared[nxt].wait(30))  # 30 s: only a guard against a hang
            self.heard += 1
            return self.answers.pop(0) if self.answers else None
        asked = len(self.requests())
        deadline = time.monotonic() + self.wait
        while len(self.requests()) <= asked and time.monotonic() < deadline:
            time.sleep(0.02)
        self.ahead.append(len(self.requests()) > asked)
        self.heard += 1
        return self.answers.pop(0) if self.answers else None


class StopAfter(Events):
    def __init__(self, n):
        self.n, self.done = n, 0

    def chunk_done(self, chunk, take, attempts):
        self.done += 1

    def cancelled(self):
        return self.done >= self.n


def journal(tmp_path, texts):
    j = Journal(tmp_path / "work")
    j.set_plan([("Fables", [Chunk(i, t, t, 0.2) for i, t in enumerate(texts)])], "voice", "settings")
    return j


def opts(tmp_path, **kw):
    return RenderOptions(output=tmp_path / "book.m4b", lang="en", qa_threshold=0.3, max_takes=2, **kw)


class Echo(Ears):
    """Hears each take as the text it was asked for, unless the script says otherwise."""

    def __init__(self, requests, order, answers=(), wait=1.5, prepared=None, nexts=None):
        super().__init__(requests, answers, wait, prepared, nexts)
        self.order = order

    def transcribe(self, audio, sr, **kw):
        text = self.order.pop(0)
        said = super().transcribe(audio, sr, **kw)
        return text if said is None else said


def drama3(tmp_path, monkeypatch):
    """A native Drama 3 engine on the fake server (the catalog's Q3 build, installed and licensed)."""
    from pathlib import Path

    from folivox.tts import builds, fish, fish_setup, licences

    monkeypatch.setattr(builds, "detect_hardware", lambda: builds.Hardware("linux", "x86_64", 64.0, 12.0))
    monkeypatch.setattr(fish_setup, "is_ready", lambda b: True)
    monkeypatch.setattr(licences, "require", lambda b: None)
    monkeypatch.setattr(fish, "to_reference_wav", lambda src, dst: Path(src))
    monkeypatch.setattr(builds, "weights_dir", lambda b: tmp_path / "w")
    return fish.FishDrama3Engine(build="drama3-native-q3", runtime="native")


@pytest.fixture(params=["cosyvoice3", "drama3"])
def engine(request, fake_engine, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAKE_SECONDS", "0.2")
    eng = native.NativeCosyVoiceEngine() if request.param == "cosyvoice3" else drama3(tmp_path, monkeypatch)
    yield eng
    eng.close()


@pytest.fixture
def prepared(engine, monkeypatch):
    """When each text's stage 1 (the server request) started: an event per text."""
    started = {t: threading.Event() for t in TEXTS}
    real = engine.prepare

    def spy(text, *a, **k):
        if text in started:
            started[text].set()
        return real(text, *a, **k)
    monkeypatch.setattr(engine, "prepare", spy)
    return started


def asked(requests):
    return [(r["input"], r["seed"]) for r in requests()]


def test_the_next_fragment_is_synthesised_while_this_one_is_checked(engine, fake_engine, prepared, tmp_path):  # noqa: F811
    voice, requests = fake_engine
    j = journal(tmp_path, TEXTS)
    ears = Echo(requests, list(TEXTS), prepared=prepared, nexts=[*TEXTS[1:], None])
    synthesize_pending(j, engine, voice, ears, opts(tmp_path), Events())
    assert ears.ahead == [True, True, True, False]  # the last fragment has nothing after it
    assert asked(requests) == [(t, seed(c.key)) for t, c in zip(TEXTS, j.chunks(), strict=True)]  # once each, in order
    assert j.pending() == []
    j.close()


def test_a_retake_of_one_fragment_while_the_next_is_in_flight_keeps_both(engine, fake_engine, tmp_path):  # noqa: F811
    voice, requests = fake_engine
    j = journal(tmp_path, TEXTS[:3])
    keys = [c.key for c in j.chunks()]
    # the first take of fragment 1 is heard wrong: it is taken again while fragment 2 is already at the server
    ears = Echo(requests, [TEXTS[0], TEXTS[0], TEXTS[1], TEXTS[2]], answers=["Nothing like it at all, no."])
    synthesize_pending(j, engine, voice, ears, opts(tmp_path), Events())
    assert asked(requests) == [(TEXTS[0], seed(keys[0])), (TEXTS[1], seed(keys[1])), (TEXTS[0], seed(keys[0], 1)),
                               (TEXTS[2], seed(keys[2]))]
    takes = [j.take(k) for k in keys]
    assert [t.takes for t in takes] == [2, 1, 1]
    assert takes[0].asr == TEXTS[0] and takes[1].asr == TEXTS[1]  # the retake is kept; fragment 2's early take too
    assert j.pending() == []
    j.close()


def test_stop_while_the_next_fragment_is_in_flight_keeps_only_what_was_checked(engine, fake_engine, prepared,  # noqa: F811
                                                                              tmp_path):
    voice, requests = fake_engine
    j = journal(tmp_path, TEXTS)
    keys = [c.key for c in j.chunks()]
    ears = Echo(requests, list(TEXTS), prepared=prepared, nexts=[TEXTS[1]])
    with pytest.raises(Cancelled):
        synthesize_pending(j, engine, voice, ears, opts(tmp_path), StopAfter(1))
    assert ears.ahead == [True]  # fragment 2 was at the server when Stop was seen
    assert asked(requests) == [(TEXTS[0], seed(keys[0])), (TEXTS[1], seed(keys[1]))]  # and nothing after it
    assert [c.key for c in j.pending()] == keys[1:]  # its unchecked take is not kept
    assert not any(p.name.endswith(".tmp.flac") for p in j.audio_dir.iterdir())

    # running again reads fragment 2 afresh, with the same seed, and finishes the chapter on the same server
    ears = Echo(requests, list(TEXTS[1:]))
    synthesize_pending(j, engine, voice, ears, opts(tmp_path), Events())
    assert asked(requests)[2:] == [(t, seed(k)) for t, k in zip(TEXTS[1:], keys[1:], strict=True)]
    assert j.pending() == [] and len({r["pid"] for r in requests()}) == 1
    j.close()


class StopDuring(Events):
    """The user presses Stop while the server works on fragment 1 (its request has started)."""

    def __init__(self, started):
        self.started = started

    def cancelled(self):
        return self.started.is_set()


def test_stop_while_a_fragment_is_at_the_server_sends_nothing_more(engine, fake_engine, prepared,  # noqa: F811
                                                                   tmp_path):
    """Review M1 (2026-12-06): a Stop pressed while fragment 1 is being made ended the render only after fragment 2's
    request too, which waited behind it at the server (a whole Drama 3 fragment, 10-40 s or minutes on a busy host).
    As before the look-ahead, fragment 1 is checked and kept, and fragment 2 is never sent."""
    voice, requests = fake_engine
    j = journal(tmp_path, TEXTS)
    keys = [c.key for c in j.chunks()]
    with pytest.raises(Cancelled):
        synthesize_pending(j, engine, voice, Echo(requests, list(TEXTS)), opts(tmp_path),
                           StopDuring(prepared[TEXTS[0]]))
    assert asked(requests) == [(TEXTS[0], seed(keys[0]))]
    assert [c.key for c in j.pending()] == keys[1:]
    j.close()


def test_a_native_s2_take_is_made_in_stage_one(fake_engine, tmp_path, monkeypatch):  # noqa: F811
    from pathlib import Path

    from folivox.tts import builds, fish, fish_setup, licences

    voice, requests = fake_engine
    monkeypatch.setattr(builds, "detect_hardware", lambda: builds.Hardware("linux", "x86_64", 64.0, 12.0))
    monkeypatch.setattr(fish_setup, "is_ready", lambda b: True)
    monkeypatch.setattr(licences, "require", lambda b: None)
    monkeypatch.setattr(fish, "to_reference_wav", lambda src, dst: Path(src))
    monkeypatch.setattr(builds, "weights_dir", lambda b: tmp_path / "w")
    s2 = fish.FishS2Engine(build="s2pro-native-q8", runtime="native")
    try:
        s2.start(voice)
        made, _ = s2.prepare("Stage one.", voice, 5)
        assert [r["input"] for r in requests()] == ["Stage one."]  # the request went out in prepare
        audio, _ = s2.finish(made, voice)
        assert len(audio) > 0 and json.dumps(requests()[0]["seed"]) == "5"
    finally:
        s2.close()


class Warnings(Events):
    def __init__(self):
        self.warnings = []

    def warning(self, message):
        self.warnings.append(message)


def test_a_drama3_take_cut_at_its_budget_is_flagged_after_the_next_fragment_was_answered(fake_engine, tmp_path,  # noqa: F811
                                                                                         monkeypatch):
    """Review H1 (2026-12-04): the server's "generation budget reached" belongs to the take it was logged for. Here the
    first fragment is cut and the second is not, and the second's request has been answered before the first is
    checked (a short line after a long paragraph, while a CPU Whisper spends 3-5 s on the long take): the first is
    still the one failed and taken again, the second is kept at its first take."""
    monkeypatch.setenv("FAKE_MODE", "budget")
    monkeypatch.setenv("FAKE_ONLY_FOR", "stopped at its budget")
    texts = ["The long paragraph that the server stopped at its budget.", "Chapter Two."]
    eng = drama3(tmp_path, monkeypatch)
    answered = threading.Event()
    real = eng.prepare

    def spy(text, *a, **k):
        out = real(text, *a, **k)
        if text == texts[1]:
            answered.set()
        return out
    monkeypatch.setattr(eng, "prepare", spy)

    class Late(Ears):
        def transcribe(self, audio, sr, **_):
            if self.heard == 0:
                assert answered.wait(30)  # the next fragment's request is done before this take is checked
            self.heard += 1
            return texts[0] if self.heard <= 2 else texts[1]

    voice, requests = fake_engine
    j = journal(tmp_path, texts)
    ev = Warnings()
    try:
        synthesize_pending(j, eng, voice, Late(requests), opts(tmp_path), ev)
    finally:
        eng.close()
    keys = [c.key for c in j.chunks()]
    assert [j.take(k).takes for k in keys] == [2, 1]  # the cut fragment was taken again, the whole one was not
    assert sum("generation budget" in w for w in ev.warnings) == 2  # both takes of the first fragment, nothing else
    j.close()


def test_a_drama3_look_ahead_fragment_that_fails_stops_the_render_at_that_fragment(fake_engine, tmp_path,  # noqa: F811
                                                                                   monkeypatch):
    """A request that fails on the Prefetcher's thread is raised when the render thread asks for that fragment, so the
    fragment before it is checked and kept, and the failed one, and everything after it, stays pending."""
    from folivox.tts import fish

    monkeypatch.setenv("FAKE_MODE", "error")
    monkeypatch.setenv("FAKE_ONLY_FOR", TEXTS[1])
    eng = drama3(tmp_path, monkeypatch)
    voice, requests = fake_engine
    j = journal(tmp_path, TEXTS[:3])
    keys = [c.key for c in j.chunks()]
    try:
        with pytest.raises(fish.FishError):
            synthesize_pending(j, eng, voice, Echo(requests, list(TEXTS)), opts(tmp_path), Events())
    finally:
        eng.close()
    assert j.take(keys[0]) is not None and j.take(keys[0]).asr == TEXTS[0]
    assert [c.key for c in j.pending()] == keys[1:]
    assert [r["input"] for r in requests()] == TEXTS[:2]  # nothing was asked after the failed fragment
    j.close()



class Sent:
    """For each text, once the engine's stage 1 for it has returned: whether it sent the request to the server (a
    native take, fish._Made) or left it for the render thread. Duck-types the events Ears waits on in its
    prepared/nexts mode, so a check sees the decision for the next fragment whatever the timing (review T1)."""

    def __init__(self):
        self.done, self.sent = threading.Event(), False

    def wait(self, timeout):
        return self.done.wait(timeout) and self.sent


def drama3_ahead(tmp_path, monkeypatch, fake_engine, texts):  # noqa: F811
    """Render the texts on a native Drama 3 engine; per check, whether the next fragment had gone to the server."""
    from folivox.tts import fish

    monkeypatch.setenv("FAKE_SECONDS", "0.2")
    eng = drama3(tmp_path, monkeypatch)
    sent = {t: Sent() for t in texts}
    real = eng.prepare

    def spy(text, *a, **k):
        try:
            out = real(text, *a, **k)
            sent[text].sent = isinstance(out[0], fish._Made)
            return out
        finally:
            sent[text].done.set()
    monkeypatch.setattr(eng, "prepare", spy)
    voice, requests = fake_engine
    j = journal(tmp_path, texts)
    ears = Echo(requests, list(texts), prepared=sent, nexts=[*texts[1:], None])
    try:
        synthesize_pending(j, eng, voice, ears, opts(tmp_path), Events())
    finally:
        eng.close()
    assert asked(requests) == [(t, seed(c.key)) for t, c in zip(texts, j.chunks(), strict=True)]
    assert j.pending() == []
    j.close()
    return ears.ahead


@pytest.mark.parametrize("free_gb, ahead", [(0.6, False), (None, False), (2.0, True)], ids=["tight", "unknown", "room"])
def test_drama3_waits_for_the_check_when_the_card_has_less_free_than_whispers_peak(free_gb, ahead, fake_engine,  # noqa: F811
                                                                                  tmp_path, monkeypatch):
    """At the studio's 31 CPU expert layers the card had 0.4-0.7 GiB free through a render, under Whisper's 1451 MiB
    peak, and a fragment sent during Whisper's check stalled in prefill (2.8, 4.2, 12.1 and 111 s against 1.7-2.8 s
    without the look-ahead, 2026-12-06): with Whisper on the card and less free than its peak, or free unknown, the
    next fragment waits for the check."""
    from folivox.qa import asr
    from folivox.tts import native_setup

    monkeypatch.setattr(asr, "card_peak_mib", lambda: 1451.0, raising=False)  # Whisper int8_float16 on the card
    monkeypatch.setattr(native_setup, "nvidia_free_gb", lambda index=None: free_gb)
    assert drama3_ahead(tmp_path, monkeypatch, fake_engine, TEXTS[:3]) == [ahead, ahead, False]


def test_drama3_reads_the_free_memory_of_the_card_its_server_runs_on(fake_engine, tmp_path, monkeypatch):  # noqa: F811
    """Review Low (2026-12-06, f2490d5): the check read card 0 whatever card the server was given. With the server on
    card 1, which has room, and card 0 short, the next fragment goes ahead."""
    from folivox.qa import asr
    from folivox.tts import native_setup

    monkeypatch.setattr(native_setup, "choose_device", lambda *a, **k: 1)
    monkeypatch.setattr(asr, "card_peak_mib", lambda: 1451.0, raising=False)
    monkeypatch.setattr(native_setup, "nvidia_free_gb", lambda index=None: {1: 4.0}.get(index, 0.6))
    assert drama3_ahead(tmp_path, monkeypatch, fake_engine, TEXTS[:3]) == [True, True, False]


def test_drama3_waits_for_the_check_while_whisper_is_still_loading(fake_engine, tmp_path, monkeypatch):  # noqa: F811
    """Review Low (2026-12-06, f2490d5): beside a warm Drama 3 server Whisper may still be loading when the next
    fragment is due; nothing is on the card yet to count, so the check let it go ahead on a tight card. While a
    load is in flight the next fragment waits for the check."""
    from folivox.qa import asr
    from folivox.tts import native_setup

    monkeypatch.setattr(asr, "loading", lambda: True)
    monkeypatch.setattr(asr, "card_peak_mib", lambda: 0.0, raising=False)  # nothing on the card yet
    monkeypatch.setattr(native_setup, "nvidia_free_gb", lambda index=None: 0.6)
    assert drama3_ahead(tmp_path, monkeypatch, fake_engine, TEXTS[:3]) == [False, False, False]
