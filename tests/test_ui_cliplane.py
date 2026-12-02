"""The clip lane: a word spoken on the server that holds the model, a cache of the clips, and the GPU given up
before any job."""
from __future__ import annotations

import contextlib
import json
import multiprocessing as mp
import os
import sys
import threading
import time
import types
import wave
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from folivox import config
from folivox.pipeline import RenderOptions
from folivox.tts import native
from folivox.tts import native_setup as ns
from folivox.ui import clip_facts, clipcache, cliplane, warm
from folivox.ui.cliplane import BUSY, FAILED, NO_VOICE, STOPPING, ClipLane, ClipRequest, route
from folivox.ui.jobs import JobManager

FAKE = Path(__file__).with_name("native_fakes.py")
T = clip_facts.Timing(load_s=10.0, clip_s=2.0, fragment_s=20.0)


def until(cond, timeout=5.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.02)


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    for k in ("FOLIVOX_RUNTIME", ns.SERVER_ENV, ns.MODEL_ENV):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv(ns.DIR_ENV, str(tmp_path / "native"))
    monkeypatch.setattr(native, "registry_dir", lambda: tmp_path / "servers")
    config.load.cache_clear()
    yield
    native.shutdown_all()
    config.load.cache_clear()


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A fake audio.cpp server, a voice, and a manager whose busy() the test sets."""
    srv, model = tmp_path / "audiocpp_server", tmp_path / "m.gguf"
    srv.write_bytes(b"x")
    model.write_bytes(b"x")
    monkeypatch.setenv(ns.SERVER_ENV, str(srv))
    monkeypatch.setenv("FOLIVOX_NATIVE_BACKEND", "cpu")  # the fakes are a CPU server
    monkeypatch.setenv(ns.MODEL_ENV, str(model))
    monkeypatch.setattr(native, "server_command", lambda server: [sys.executable, str(FAKE)])
    monkeypatch.setattr(native.Server, "log_tail", staticmethod(lambda n=600: ""))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "requests.jsonl"))
    wav = tmp_path / "ref.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\0\0" * 24000 * 6)
    monkeypatch.setattr(native, "reference_wav", lambda voice, rate=24000: voice.wav)
    lanes: list[ClipLane] = []

    class Studio:
        def __init__(self):
            self.tmp_path, self.wav = tmp_path, wav
            self.busy = False

        def requests(self):
            p = tmp_path / "requests.jsonl"
            return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

        def registry(self):
            d = tmp_path / "servers"
            return sorted(d.glob("*.json")) if d.exists() else []

        def opts(self, **kw):
            base = dict(output=tmp_path / "x.m4b", tts="cosyvoice3", runtime="native", voice_wav=wav,
                        voice_text="Привет, мир.")
            return RenderOptions(**{**base, **kw})

        def req(self, word="Zarathustra", say=None, pid="p", opts=None, stamp=None, **kw):
            return ClipRequest(pid, "book", word, say, opts or self.opts(), "v1",
                               stamp or cliplane.voice_stamp(wav), "en", **kw)

        def lane(self, **kw):
            kw.setdefault("share", "queue")
            kw.setdefault("timings", {"cosyvoice3": T})
            lane = ClipLane(tmp_path / "data", self.manager, **kw)
            lanes.append(lane)
            return lane

        def make(self, lane, req):
            prep = lane.prepare(req)
            return lane.submit(req, prep), prep

    s = Studio()
    s.manager = types.SimpleNamespace(busy=lambda: s.busy, current=None, gen_current=None,
                                      before_start=contextlib.nullcontext)
    s.set_current = lambda job: setattr(s.manager, "current", job)
    yield s
    for lane in lanes:
        lane.close()
    assert not [t for t in threading.enumerate() if t.name.startswith("folivox-clip")]
    assert not mp.active_children()


def pcm(seconds=0.1):
    return np.full(int(24000 * seconds), 0.1, dtype=np.float32)


# -- routing ------------------------------------------------------------------------------------------------------

SPEC = native.Spec(Path("s"), Path("m"), "cpu")


@pytest.mark.parametrize("spec,online,busy,registered,share,expect", [
    (None, True, True, False, "never", "cloud"),
    (SPEC, True, True, True, "queue", "cloud"),
    (None, False, True, False, "queue", "wait_other"),
    (None, False, False, False, "queue", "child"),
    (SPEC, False, True, True, "queue", "render_server"),
    (SPEC, False, True, True, "retry", "render_server"),
    (SPEC, False, True, True, "never", "wait_other"),
    (SPEC, False, True, False, "queue", "wait_other"),
    (SPEC, False, False, False, "queue", "own_server"),
    (SPEC, False, False, True, "never", "own_server"),
])
def test_routing(spec, online, busy, registered, share, expect):
    assert route(spec, online, busy, registered, share) == expect


# -- through the render's server, waiting, and the lane's own server ---------------------------------------------------

def test_a_clip_goes_to_the_running_renders_server(studio):
    lane = studio.lane()
    server = native.acquire(lane.prepare(studio.req()).spec)  # what a render child holds
    try:
        studio.busy = True
        clip, _ = studio.make(lane, studio.req())
        assert clip.reason == "fragment" and clip.seconds == round(T.fragment_s + T.clip_s)
        assert clip.done.wait(5) and clip.state == "done" and clip.path.is_file()
        assert [r["pid"] for r in studio.requests()] == [server.proc.pid]
        assert len(native._servers) == 1 and len(studio.registry()) == 1
    finally:
        native.release(server, idle=0)


def test_a_clip_for_another_reader_waits_for_that_render(studio, monkeypatch):
    lane = studio.lane()
    studio.busy = True
    studio.set_current(types.SimpleNamespace(state="running", total_chars=1000, done_chars=500,
                                             events=[{"t": time.time() - 60}]))
    started = []
    real = native.acquire
    monkeypatch.setattr(native, "acquire", lambda spec: (started.append(spec), real(spec))[1])
    clip, _ = studio.make(lane, studio.req())
    assert (clip.state, clip.reason, clip.seconds) == ("waiting", "other_reader", 60)
    time.sleep(0.6)
    assert clip.state == "waiting" and not started and not studio.registry()
    studio.busy = False
    assert clip.done.wait(10) and clip.state == "done" and len(started) == 1 and len(studio.registry()) == 1


def test_a_render_that_has_not_reported_yet_has_no_estimate(studio):
    lane = studio.lane()
    studio.busy = True
    studio.set_current(types.SimpleNamespace(state="running", total_chars=1000, done_chars=0, events=[]))
    clip, _ = studio.make(lane, studio.req())
    assert (clip.reason, clip.seconds) == ("other_reader", None)


def test_an_idle_gpu_loads_the_reader_once_and_keeps_it_warm(studio):
    lane = studio.lane()
    first, _ = studio.make(lane, studio.req("Zarathustra"))
    assert first.reason == "loading" and first.seconds == round(T.load_s + T.clip_s)
    assert first.done.wait(15) and first.state == "done"
    second, _ = studio.make(lane, studio.req("Golgotha"))
    assert second.reason is None and second.seconds is None
    assert second.done.wait(10) and second.state == "done"
    assert len(studio.registry()) == 1 and len({r["pid"] for r in studio.requests()}) == 1


def test_a_render_waits_for_the_clip_in_flight_and_the_lanes_server_stops_first(studio, monkeypatch):
    monkeypatch.setenv("FAKE_SECONDS", "0.5")
    lane = studio.lane()
    ended, inside = [], {}
    lane.on_end = lambda c: ended.append(time.monotonic())
    clip, _ = studio.make(lane, studio.req("Zarathustra"))
    until(lambda: clip.state == "making")

    def hand_over():
        with lane.handoff():
            inside["at"] = time.monotonic()
            inside["servers"] = dict(native._servers)
            inside["files"] = studio.registry()
            other, _ = studio.make(lane, studio.req("Golgotha"))  # a clip while the job is starting
            inside["other"] = other
            studio.busy = True  # the job counts as running now
    t = threading.Thread(target=hand_over)
    t.start()
    t.join(15)
    assert clip.state == "done" and inside["at"] >= ended[0]
    assert inside["servers"] == {} and inside["files"] == []
    other = inside["other"]
    until(lambda: other.reason == "other_reader")
    time.sleep(0.3)
    assert other.state == "waiting" and not studio.registry() and not native._servers
    studio.busy = False
    assert other.done.wait(10)


def test_the_lane_never_starts_a_server_while_a_job_runs(studio, monkeypatch):
    calls = []
    monkeypatch.setattr(native, "acquire", lambda spec: calls.append(spec))
    lane = studio.lane()
    studio.busy = True  # a PyTorch render: nothing registered
    clip, _ = studio.make(lane, studio.req())
    time.sleep(0.6)
    assert clip.state == "waiting" and clip.reason == "other_reader" and calls == []


@pytest.mark.parametrize("share", ["retry", "queue", "never"])
def test_retry_and_never(studio, monkeypatch, share):
    monkeypatch.setenv("FAKE_SERVE", "busy")
    monkeypatch.setenv("FAKE_SECONDS", "1.0")
    monkeypatch.setattr(cliplane, "RETRY_EVERY", 0.1)
    lane = studio.lane(share=share)
    server = native.acquire(lane.prepare(studio.req()).spec)
    studio.busy = True
    long = threading.Thread(target=native.speech_request,
                            args=(server.port, "cosyvoice3", "long long long", studio.wav, "t", 1, 30))
    long.start()
    try:
        until(lambda: studio.requests())
        clip, _ = studio.make(lane, studio.req("Zarathustra"))
        if share == "never":
            time.sleep(0.5)
            assert clip.state == "waiting" and clip.reason == "other_reader"
            assert [r["input"] for r in studio.requests()] == ["long long long"]
        elif share == "queue":
            assert clip.done.wait(5) and (clip.state, clip.error) == ("error", BUSY)
        else:
            assert clip.done.wait(10) and clip.state == "done"
            assert len([r for r in studio.requests() if r["input"] != "long long long"]) >= 2
    finally:
        long.join()
        native.release(server, idle=0)


def test_a_clip_is_routed_again_at_each_attempt(studio):
    lane = studio.lane()
    studio.busy = True
    clip, prep = studio.make(lane, studio.req())
    assert clip.reason == "other_reader"
    server = native.acquire(prep.spec)  # the render's server comes up while the clip waits
    try:
        assert clip.done.wait(10) and clip.state == "done" and clip.reason == "fragment"
        assert [r["pid"] for r in studio.requests()] == [server.proc.pid]
    finally:
        native.release(server, idle=0)


def test_a_server_that_dies_under_a_clip_ends_it_with_a_message_not_a_hang(studio, monkeypatch):
    monkeypatch.setattr(native.Remote, "speech", lambda self, *a: (_ for _ in ()).throw(TimeoutError("timed out")))
    lane = studio.lane()
    server = native.acquire(lane.prepare(studio.req()).spec)
    try:
        studio.busy = True
        clip, _ = studio.make(lane, studio.req())
        assert clip.done.wait(5) and clip.state == "error" and clip.error == FAILED
    finally:
        native.release(server, idle=0)


# -- the cache key -----------------------------------------------------------------------------------------------

def test_the_cache_key_changes_when_and_only_when_what_is_sent_changes(studio, tmp_path):
    lane = studio.lane()
    pron = tmp_path / "book.txt"
    pron.write_text("Zed = Zedd\n", encoding="utf-8")

    def key(**kw):
        opts = studio.opts(pronounce=(pron,), **kw.pop("opts", {}))
        return lane.prepare(studio.req(opts=opts, **kw)).key
    base = key(word="Zarathustra")
    pron.write_text("Zed = Zedd\nGolgotha = Gol-go-tha\n", encoding="utf-8")
    assert key(word="Zarathustra") == base  # an unrelated entry
    assert key(word="Zarathustra", say="Zarathoostra") != base
    assert key(word="Zarathustra", opts={"speed": 1.2}) != base
    st = studio.wav.stat()
    os.utime(studio.wav, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert key(word="Zarathustra", stamp=cliplane.voice_stamp(studio.wav)) == base  # touched: the same recording is sent
    data = studio.wav.read_bytes()
    studio.wav.write_bytes(data[:-64] + bytes(255 - b for b in data[-64:]))
    assert key(word="Zarathustra", stamp=cliplane.voice_stamp(studio.wav)) != base  # another recording
    studio.wav.write_bytes(data)
    assert key(word="Zarathustra", stamp=cliplane.voice_stamp(studio.wav, "Другой текст.")) != base  # another transcript
    assert key(word="Zarathustra") == base
    (tmp_path / "config.toml").write_text('[runtime.native]\nweight_type = "bf16"\n', encoding="utf-8")
    config.load.cache_clear()
    assert key(word="Zarathustra") != base


def test_a_cached_clip_is_immediate_and_free(studio):
    calls, started, ended = [], [], []
    lane = studio.lane(synth=lambda req, text: (calls.append(text.text), (pcm(), 24000, 0.0))[1])
    lane.on_start, lane.on_end = started.append, ended.append
    first, _ = studio.make(lane, studio.req())
    assert first.done.wait(5) and first.state == "done"
    second, _ = studio.make(lane, studio.req(pid="q"))
    assert second.state == "done" and second.path == first.path and second.done.is_set()
    assert len(calls) == 1 and len(started) == 1 and len(ended) == 2


def test_a_paid_reader_is_billed_and_never_waits_for_the_gpu(studio, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    lane = studio.lane(synth=lambda req, text: (pcm(), 24000, 0.02))
    studio.busy = True
    req = studio.req(opts=studio.opts(tts="openai", runtime="", tts_model="gpt-4o-mini-tts"))
    clip, prep = studio.make(lane, req)
    assert prep.spec is None and prep.family is None
    assert clip.done.wait(5) and clip.state == "done" and clip.usd == 0.02 and clip.reason is None


# -- turns -------------------------------------------------------------------------------------------------------

def test_one_in_flight_per_person_and_people_take_turns(studio):
    gate, made, ended = threading.Event(), [], []

    def synth(req, text):
        made.append(req.word)
        assert gate.wait(10)
        return pcm(), 24000, 0.0
    lane = studio.lane(synth=synth)
    lane.on_end = ended.append
    a, _ = studio.make(lane, studio.req("Alpha", pid="p"))
    until(lambda: a.state == "making")
    b, _ = studio.make(lane, studio.req("Beta", pid="p"))
    assert b.state == "waiting"
    c, _ = studio.make(lane, studio.req("Gamma", pid="p"))
    assert b.state == "cancelled" and b.done.is_set() and b in ended and c.state == "waiting"
    d, _ = studio.make(lane, studio.req("Delta", pid="q"))
    assert made == ["Alpha"]
    gate.set()
    for clip in (a, c, d):
        assert clip.done.wait(5) and clip.state == "done"
    assert made == ["Alpha", "Delta", "Gamma"]
    assert lane.get(a.id) is a and lane.cancel(a.id) is a and a.state == "done"


def test_clips_asked_ahead_never_cancel_or_get_cancelled_and_wait_behind_the_persons_own(studio):
    gate, made = threading.Event(), []

    def synth(req, text):
        made.append(req.word)
        assert gate.wait(10)
        return pcm(), 24000, 0.0
    lane = studio.lane(synth=synth)
    a, _ = studio.make(lane, studio.req("Alpha", pid="p"))
    until(lambda: a.state == "making")
    ahead = [studio.make(lane, studio.req("Use", pid="p", ahead=True, context=f"Use{i} was said."))[0]
             for i in range(3)]  # one sheet's batch: three sentences with the same word
    b, _ = studio.make(lane, studio.req("Beta", pid="p"))
    assert [x.state for x in ahead] == ["waiting"] * 3
    c, _ = studio.make(lane, studio.req("Gamma", pid="p"))
    assert b.state == "cancelled" and [x.state for x in ahead] == ["waiting"] * 3
    gate.set()
    for clip in (a, c, *ahead):
        assert clip.done.wait(5) and clip.state == "done"
    assert made == ["Alpha", "Gamma", "Use", "Use", "Use"]


def test_one_batch_asked_ahead_per_person_and_a_new_sheets_batch_replaces_it(studio):
    gate = threading.Event()
    lane = studio.lane(synth=lambda req, text: (gate.wait(10), (pcm(), 24000, 0.0))[1])
    hold, _ = studio.make(lane, studio.req("Hold", pid="p"))
    until(lambda: hold.state == "making")
    first = [studio.make(lane, studio.req("Telemachus", pid="p", ahead=True, context=f"Telemachus {i}."))[0]
             for i in range(3)]
    with pytest.raises(cliplane.AheadSkipped):  # a fourth for the same sheet is not asked
        studio.make(lane, studio.req("Telemachus", pid="p", ahead=True, context="Telemachus 3."))
    other, _ = studio.make(lane, studio.req("Ahriman", pid="q", ahead=True, context="Ahriman spoke."))
    assert [c.state for c in first] == ["waiting"] * 3  # someone else's sheet cancels nothing of p's
    second = [studio.make(lane, studio.req("Eurydice", pid="p", ahead=True, context=f"Eurydice {i}."))[0]
              for i in range(3)]
    assert [c.state for c in first] == ["cancelled"] * 3 and [c.state for c in second] == ["waiting"] * 3
    gate.set()
    for clip in (hold, other, *second):
        assert clip.done.wait(5) and clip.state == "done"


def test_a_press_joins_the_same_clip_asked_ahead_instead_of_making_a_second(studio):
    gate, made = threading.Event(), []

    def synth(req, text):
        made.append(text)
        assert gate.wait(10)
        return pcm(), 24000, 0.0
    lane = studio.lane(synth=synth)
    hold, _ = studio.make(lane, studio.req("Hold", pid="p"))
    until(lambda: hold.state == "making")
    early = [studio.make(lane, studio.req("Telemachus", pid="p", ahead=True, context=f"Telemachus {i}."))[0]
             for i in range(2)]
    pressed, _ = studio.make(lane, studio.req("Telemachus", pid="p", context="Telemachus 1."))
    assert pressed is early[1] and early[0].state == "waiting"  # joined, and the other one is left alone
    gate.set()
    for clip in (hold, *early):
        assert clip.done.wait(5) and clip.state == "done"
    assert len(made) == 3 and made[1].source == "Telemachus one."  # the pressed one was made first, once
    again, _ = studio.make(lane, studio.req("Telemachus", pid="p", ahead=True, context="Telemachus 1."))
    assert again.state == "done" and len(made) == 3


def test_a_clip_someone_else_made_meanwhile_is_taken_from_the_cache(studio):
    gate, made = threading.Event(), []

    def synth(req, text):
        made.append(req.pid)
        assert gate.wait(10)
        return pcm(), 24000, 0.0
    lane = studio.lane(synth=synth)
    ends = []
    lane.on_end = lambda clip: ends.append((clip.pid, clip.cached))
    hold, _ = studio.make(lane, studio.req("Hold", pid="p"))
    until(lambda: hold.state == "making")
    mine, _ = studio.make(lane, studio.req("Telemachus", pid="p", ahead=True, context="Telemachus wept."))
    theirs, _ = studio.make(lane, studio.req("Telemachus", pid="q", context="Telemachus wept."))
    gate.set()
    for clip in (hold, mine, theirs):
        assert clip.done.wait(5) and clip.state == "done"
    assert made == ["p", "q"] and mine.cached and ("p", True) in ends


def test_a_pressed_clip_is_not_told_to_wait_for_others_clips_asked_ahead(studio):
    gate = threading.Event()
    lane = studio.lane(synth=lambda req, text: (gate.wait(10), (pcm(), 24000, 0.0))[1])
    hold, _ = studio.make(lane, studio.req("Hold", pid="p"))
    until(lambda: hold.state == "making")
    lane.cancel(studio.make(lane, studio.req("Gamma", pid="q"))[0].id)  # q comes before r in the round robin
    before, _ = studio.make(lane, studio.req("Alpha", pid="r"))
    lane.cancel(before.id)
    for i in range(3):
        studio.make(lane, studio.req("Use", pid="q", ahead=True, context=f"Use {i}."))
    after, _ = studio.make(lane, studio.req("Beta", pid="r"))
    assert after.seconds == before.seconds
    gate.set()
    assert after.done.wait(5)


def test_anyones_clip_goes_before_clips_asked_ahead(studio):
    gate, made = threading.Event(), []

    def synth(req, text):
        made.append(req.word)
        assert gate.wait(10)
        return pcm(), 24000, 0.0
    lane = studio.lane(synth=synth)
    hold, _ = studio.make(lane, studio.req("Hold", pid="r"))
    until(lambda: hold.state == "making")
    early, _ = studio.make(lane, studio.req("Use0", pid="p", ahead=True))
    later, _ = studio.make(lane, studio.req("Delta", pid="q"))
    gate.set()
    for clip in (hold, early, later):
        assert clip.done.wait(5) and clip.state == "done"
    assert made == ["Hold", "Delta", "Use0"]


def test_a_clip_asked_ahead_waits_for_a_render_instead_of_sharing_its_server(studio):
    lane = studio.lane()
    server = native.acquire(lane.prepare(studio.req()).spec)  # what a render child holds
    try:
        studio.busy = True
        clip, _ = studio.make(lane, studio.req(ahead=True))
        time.sleep(0.4)
        assert clip.state == "waiting" and studio.requests() == []
    finally:
        native.release(server, idle=0)
        studio.busy = False
    assert clip.done.wait(5) and clip.state == "done"


def test_a_job_starting_does_not_make_clips_asked_ahead(studio, monkeypatch):
    monkeypatch.setattr(cliplane, "POLL", 60.0)
    made = []
    lane = studio.lane(synth=lambda req, text: (made.append(req.word), (pcm(), 24000, 0.0))[1])
    studio.busy = True
    normal, _ = studio.make(lane, studio.req("Alpha", pid="p"))
    early, _ = studio.make(lane, studio.req("Use0", pid="q", ahead=True))
    studio.busy = False  # the render ended
    with lane.handoff():
        studio.busy = True  # the next job counts as running
        assert made == ["Alpha"] and normal.state == "done" and early.state == "waiting"
    studio.busy = False
    assert early.done.wait(5) and made == ["Alpha", "Use0"]


def test_a_waiting_clip_can_be_cancelled_and_old_ones_are_forgotten(studio):
    now = [1000.0]
    lane = studio.lane(synth=lambda req, text: (pcm(), 24000, 0.0), clock=lambda: now[0])
    studio.busy = True
    clip, _ = studio.make(lane, studio.req())
    assert lane.cancel(clip.id) is clip and clip.state == "cancelled" and clip.done.is_set()
    now[0] += cliplane.KEEP_CLIPS + 1
    assert lane.get(clip.id) is None


# -- the cache ----------------------------------------------------------------------------------------------------

def test_a_cache_writes_to_a_name_of_its_own_and_sweeps_old_leftovers(tmp_path):
    cache = clipcache.ClipCache(tmp_path / "clips")
    key = cache.key("s", "v", "st", 1.0, "same")
    errors = []

    def put():
        try:
            cache.put(key, np.full(2400, 0.1, dtype=np.float32), 24000)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=put) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and cache.get(key) is not None and not list((tmp_path / "clips").glob("*.part"))
    old, fresh = tmp_path / "clips" / "a.part", tmp_path / "clips" / "b.part"
    old.write_bytes(b"x")
    fresh.write_bytes(b"x")
    now = time.time()
    os.utime(old, (now - 7200, now - 7200))
    cache.prune(now)
    assert not old.exists() and fresh.exists() and cache.get(key) is not None


def test_the_cache_keeps_to_its_cap(tmp_path, monkeypatch):
    cache = clipcache.ClipCache(tmp_path / "clips")
    rng = np.random.default_rng(1)
    audio = lambda: rng.uniform(-0.5, 0.5, 2400).astype(np.float32)  # noqa: E731
    k = [cache.key("s", "v", "st", 1.0, w) for w in "abc"]
    assert len(set(k)) == 3 and len(k[0]) == 64
    a = cache.put(k[0], audio(), 24000)
    b = cache.put(k[1], audio(), 24000)
    assert not list((tmp_path / "clips").glob("*.part"))
    monkeypatch.setattr(clipcache, "CACHE_BYTES", 2 * max(a.stat().st_size, b.stat().st_size) + 100)
    now = time.time()
    os.utime(a, (now - 200, now - 200))
    os.utime(b, (now - 100, now - 100))
    assert cache.get(k[0]) == a  # a is the most recently read now
    assert cache.get("nothing") is None
    cache.put(k[2], audio(), 24000)
    assert cache.get(k[1]) is None and a.exists() and (tmp_path / "clips" / f"{k[2]}.flac").exists()
    old = tmp_path / "clips" / f"{k[2]}.flac"
    os.utime(old, (now - 31 * 86400, now - 31 * 86400))
    cache.prune(now)
    assert not old.exists() and a.exists()


# -- PyTorch: a child process --------------------------------------------------------------------------------------

def test_a_child_serves_pytorch_clips_when_idle_and_waits_during_a_render(studio, monkeypatch):
    monkeypatch.setattr(cliplane, "CHILD_TARGET", "render_fakes:clip_child")
    lane = studio.lane()
    opts = studio.opts(runtime="pytorch")
    studio.busy = True
    waiting, prep = studio.make(lane, studio.req("Zarathustra", opts=opts))
    assert prep.spec is None and (waiting.state, waiting.reason) == ("waiting", "other_reader")
    time.sleep(0.4)
    assert waiting.state == "waiting"
    studio.busy = False
    assert waiting.done.wait(30) and waiting.state == "done"
    with sf.SoundFile(str(waiting.path)) as f:
        assert f.samplerate == 24000 and f.frames > 0
    with lane.handoff():  # the job's start stops the child
        assert not mp.active_children()


# -- supersede and cancel against the worker -------------------------------------------------------------------------

def pause_worker(lane, monkeypatch):
    """The lane's worker stops once between choosing a route and claiming the clip."""
    inside, go, first = threading.Event(), threading.Event(), []
    real = lane._route_now

    def slow(item):
        r = real(item)
        if threading.current_thread().name == "folivox-clip-lane" and not first:
            first.append(1)
            inside.set()
            assert go.wait(10)
        return r
    monkeypatch.setattr(lane, "_route_now", slow)
    return inside, go


def quick_lane(studio, made, ended):
    lane = studio.lane(synth=lambda req, text: (made.append(req.word), (pcm(), 24000, 0.0))[1])
    lane.on_end = ended.append
    return lane


def test_a_clip_superseded_while_the_worker_holds_it_is_not_made(studio, monkeypatch):
    made, ended = [], []
    lane = quick_lane(studio, made, ended)
    inside, go = pause_worker(lane, monkeypatch)
    a, _ = studio.make(lane, studio.req("Alpha"))
    assert inside.wait(5)
    b, _ = studio.make(lane, studio.req("Beta"))
    assert a.state == "cancelled" and a.done.is_set()
    go.set()
    assert b.done.wait(5) and b.state == "done"
    assert made == ["Beta"] and ended.count(a) == 1 and a.state == "cancelled"
    c, _ = studio.make(lane, studio.req("Gamma"))  # the lane lives on
    assert c.done.wait(5) and c.state == "done"


def test_a_clip_cancelled_while_the_worker_holds_it_is_not_made(studio, monkeypatch):
    made, ended = [], []
    lane = quick_lane(studio, made, ended)
    inside, go = pause_worker(lane, monkeypatch)
    a, _ = studio.make(lane, studio.req("Alpha"))
    assert inside.wait(5)
    assert lane.cancel(a.id) is a and a.state == "cancelled"
    go.set()
    c, _ = studio.make(lane, studio.req("Gamma", pid="q"))
    assert c.done.wait(5) and c.state == "done"
    assert made == ["Gamma"] and ended.count(a) == 1 and a.state == "cancelled"


def test_cancelling_a_clip_that_is_being_made_leaves_it_making(studio):
    gate = threading.Event()
    lane = studio.lane(synth=lambda req, text: (gate.wait(10), (pcm(), 24000, 0.0))[1])
    a, _ = studio.make(lane, studio.req("Alpha"))
    until(lambda: a.state == "making")
    assert lane.cancel(a.id) is a and a.state == "making" and not a.done.is_set()
    gate.set()
    assert a.done.wait(5) and a.state == "done"


def test_a_clip_that_breaks_the_lane_fails_alone(studio, monkeypatch):
    lane = studio.lane(synth=lambda req, text: (pcm(), 24000, 0.0))
    real = lane._route_now

    def route_now(item):
        if item.clip.word == "Alpha" and threading.current_thread().name == "folivox-clip-lane":
            raise RuntimeError("/secret/path exploded")
        return real(item)
    monkeypatch.setattr(lane, "_route_now", route_now)
    a, _ = studio.make(lane, studio.req("Alpha"))
    b, _ = studio.make(lane, studio.req("Beta", pid="q"))
    assert a.done.wait(5) and (a.state, a.error) == ("error", FAILED)
    assert b.done.wait(5) and b.state == "done"


# -- what a person reads -------------------------------------------------------------------------------------------

def test_a_person_only_ever_reads_the_pinned_strings(studio):
    def broken(req, text):
        raise OSError("/home/someone/secret/path is unreadable")
    lane = studio.lane(synth=broken)
    clip, _ = studio.make(lane, studio.req())
    assert clip.done.wait(5) and clip.error == FAILED and "secret" not in clip.error
    assert (NO_VOICE, STOPPING, FAILED) == ("Choose a voice for the reader first.", "The studio is stopping.",
                                            "Couldn't say this word. Try again.")
    for status in (503, 429, 409):
        assert cliplane._message(native.Refused(status, "x")) == BUSY
    for e in (native.Refused(400, "bad reference /x"), ValueError("v"), TimeoutError(), native.ServerGone("g"),
              RuntimeError("r")):
        assert cliplane._message(e) == FAILED


def test_a_clip_without_a_voice_says_so(studio):
    lane = studio.lane()
    clip, _ = studio.make(lane, studio.req(opts=studio.opts(voice_wav=None)))
    assert clip.done.wait(5) and clip.error == NO_VOICE


# -- the wait that is told -----------------------------------------------------------------------------------------

def test_a_clip_that_loads_is_not_told_it_is_in_line(studio, monkeypatch):
    lane = studio.lane(synth=lambda req, text: (pcm(), 24000, 0.0))
    inside, go = pause_worker(lane, monkeypatch)
    a, _ = studio.make(lane, studio.req("Alpha", pid="p"))
    assert a.reason == "loading"
    assert inside.wait(5)
    d, _ = studio.make(lane, studio.req("Delta", pid="q"))
    assert (d.reason, d.seconds) == ("line", round(T.clip_s))
    go.set()
    assert a.done.wait(5) and d.done.wait(5)
    assert a.reason == "loading" and a.seconds == round(T.load_s + T.clip_s)


# -- the child that went idle ---------------------------------------------------------------------------------------

def test_a_child_that_left_is_replaced_once_and_the_clip_is_made(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(cliplane, "CHILD_TARGET", "render_fakes:clip_child_leaves_once")
    monkeypatch.setenv("FAKE_MARK", str(tmp_path / "left"))
    lane = studio.lane()
    clip, _ = studio.make(lane, studio.req(opts=studio.opts(runtime="pytorch")))
    assert clip.done.wait(60) and clip.state == "done"
    assert (tmp_path / "left").exists()


# -- a job that cannot start --------------------------------------------------------------------------------------

def test_a_hand_over_for_a_start_that_is_refused_leaves_nothing_held_or_stopped(studio, monkeypatch):
    monkeypatch.setenv(warm.KEEP_ENV, "0")  # kept warm, the render's own server would stay (tests/test_warm.py)
    gate = threading.Event()
    real = JobManager(lambda book, opts, events: (gate.wait(10), opts.output)[1])
    lane = studio.lane(share="queue")
    studio.manager.busy = real.busy
    real.before_start = lane.handoff
    clip, _ = studio.make(lane, studio.req("Zarathustra"))
    assert clip.done.wait(15)  # the lane's server is warm and idle
    assert native._servers
    opts = studio.opts()
    first = real.start("render", "b1", None, opts)
    try:
        assert not native._servers  # the hand-over freed the GPU for the first job
        with pytest.raises(RuntimeError):
            real.start("render", "b1", None, opts)
        assert lane._gpu.acquire(timeout=1)  # nothing left held
        lane._gpu.release()
        other, _ = studio.make(lane, studio.req("Golgotha"))
        until(lambda: other.reason == "other_reader")
        assert other.state == "waiting" and not native._servers
    finally:
        gate.set()
    until(lambda: first.state == "done")
    assert other.done.wait(15) and other.state == "done"


def test_a_refused_start_does_not_stop_a_server_that_is_warm(studio):
    lane = studio.lane()
    clip, _ = studio.make(lane, studio.req("Zarathustra"))
    assert clip.done.wait(15)
    studio.busy = True  # a job is running already: the start will be refused
    with lane.handoff():
        pass
    assert len(native._servers) == 1 and len(studio.registry()) == 1


# -- a job's start: the clips waiting at that moment go first -----------------------------------------------------

def test_a_clip_waiting_when_a_render_ends_is_made_before_the_next_job_starts(studio, monkeypatch):
    monkeypatch.setattr(cliplane, "POLL", 60.0)  # the worker never looks again by itself: no polling decides
    gate, made = threading.Event(), []
    real = JobManager(lambda book, opts, events: (gate.wait(10), opts.output)[1])
    lane = studio.lane(synth=lambda req, text: (made.append(req.word), (pcm(), 24000, 0.0))[1])
    studio.manager.busy = real.busy
    real.before_start = lane.handoff
    looked = threading.Event()
    route_now = lane._route_now

    def seen(item):
        r = route_now(item)
        if threading.current_thread().name == "folivox-clip-lane":
            looked.set()
        return r
    monkeypatch.setattr(lane, "_route_now", seen)
    opts = studio.opts()
    first = real.start("render", "b1", None, opts)
    clip, _ = studio.make(lane, studio.req("Zarathustra"))
    assert looked.wait(5)  # the worker has seen the render: the clip waits for it
    assert (clip.state, clip.reason) == ("waiting", "other_reader")
    gate.set()
    until(lambda: first.state == "done")
    assert clip.state == "waiting" and made == []
    second = real.start("render", "b2", None, opts)  # the queue's next entry
    assert clip.state == "done" and made == ["Zarathustra"]
    until(lambda: second.state == "done")


def test_a_job_gives_the_waiting_clips_30_s_at_most(studio, monkeypatch):
    monkeypatch.setattr(cliplane, "POLL", 60.0)
    now, made = [0.0], []

    def synth(req, text):
        made.append(req.word)
        now[0] += 20.0
        return pcm(), 24000, 0.0
    lane = studio.lane(synth=synth, clock=lambda: now[0])
    studio.busy = True
    clips = [studio.make(lane, studio.req(w, pid=p))[0] for w, p in (("Alpha", "p"), ("Beta", "q"), ("Gamma", "r"))]
    studio.busy = False  # the render ended
    with lane.handoff():
        studio.busy = True  # the job counts as running
        assert made == ["Alpha", "Beta"] and [c.state for c in clips] == ["done", "done", "waiting"]
    studio.busy = False
    assert clips[2].done.wait(5) and made == ["Alpha", "Beta", "Gamma"]


def test_a_job_waiting_to_start_is_not_held_back_by_new_clips(studio, monkeypatch):
    gate, made = threading.Event(), []
    now = [0.0]

    def synth(req, text):
        made.append(req.word)
        if req.word == "Alpha":
            assert gate.wait(10)
        now[0] += 20.0
        return pcm(), 24000, 0.0
    lane = studio.lane(synth=synth, clock=lambda: now[0])
    alpha, _ = studio.make(lane, studio.req("Alpha", pid="p"))
    until(lambda: alpha.state == "making")
    inside = {}

    def start_job():
        with lane.handoff():
            inside["made"] = list(made)
            studio.busy = True
    t = threading.Thread(target=start_job)
    t.start()
    until(lambda: lane._yielding)
    later = [studio.make(lane, studio.req(w, pid=p))[0] for w, p in (("Beta", "q"), ("Gamma", "r"), ("Delta", "s"))]
    gate.set()
    t.join(15)
    assert inside["made"] == ["Alpha", "Beta", "Gamma"]  # 30 s from when the job's turn came, then the job
    assert later[2].state == "waiting"
    studio.busy = False
    assert later[2].done.wait(5)


# -- sharing is decided per reader family (clip_facts.SHARE_BY) -----------------------------------------------------

def _item(family, spec=SPEC):
    return types.SimpleNamespace(prep=types.SimpleNamespace(spec=spec, family=family), online=False)


@pytest.mark.parametrize("family,expect", [("fish_audio", "render_server"), ("cosyvoice3", "render_server"),
                                           ("fish_drama3", "wait_other"), ("unmeasured", "wait_other")])
def test_a_clip_during_a_render_goes_by_its_family(studio, monkeypatch, family, expect):
    monkeypatch.setattr(native, "lookup", lambda key: object())
    lane = studio.lane(share=None)
    studio.busy = True
    assert lane._route_now(_item(family)) == expect


def test_an_explicit_share_overrides_every_family(studio, monkeypatch):
    monkeypatch.setattr(native, "lookup", lambda key: object())
    lane = studio.lane(share="never")
    studio.busy = True
    assert lane._route_now(_item("fish_audio")) == "wait_other"


def test_the_estimate_for_a_shared_render_uses_the_family_s_fragment_time(studio, monkeypatch):
    monkeypatch.setattr(native, "lookup", lambda key: object())
    lane = studio.lane(share=None, timings=cliplane.clip_facts.TIMINGS)
    studio.busy = True
    clip, prep = studio.make(lane, studio.req())
    item = _item("fish_audio")
    item.clip = types.SimpleNamespace(pid="p", reason=None, seconds=None)
    lane._describe(item, "render_server", queued=False)
    assert (item.clip.reason, item.clip.seconds) == ("fragment", round(15.3 + 0.6))
