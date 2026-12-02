"""The clip lane: a word spoken on its own, outside the render queue.

A clip is made on the native server that already holds the model: the render's server while a render runs (only
when clip_facts.share_for says that is safe), the lane's own server when the GPU is idle, a PyTorch child process when
the reader has no server, or the provider for a paid reader. A clip never loads a second copy of a model beside a
render's: it waits for the render instead. Before any job starts, ``ClipLane.handoff`` makes the local clips
waiting at that moment (for HANDOFF_FOR seconds at most), then gives the GPU back.
"""
from __future__ import annotations

import contextlib
import importlib
import multiprocessing as mp
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

import numpy as np

from folivox import config, diag
from folivox.pipeline import (
    ClipText,
    Events,
    RenderOptions,
    _cloud_voice,
    _seed,
    clip_text,
    context_clip_text,
    engine_class,
    is_cloud,
    is_fish,
    load_engine,
    take_settings,
    tone_clip_text,
)
from folivox.tts import native, voxcpm2
from folivox.tts.base import synth_timeout
from folivox.ui import clip_facts, warm
from folivox.ui.clipcache import ClipCache

BUSY = "The reader is busy; try again in a minute."
NO_VOICE = "Choose a voice for the reader first."
STOPPING = "The studio is stopping."
FAILED = "Couldn't say this word. Try again."  # every other failure: the cause goes to the log, never to the person
ONLINE_POOL = 2  # clips made at once at a paid reader (inside the provider's own limiter)
RETRY_EVERY = 1.0  # seconds between resends to a server that is busy
BUSY_GIVE_UP = 300.0  # seconds after which a resend gives up
KEEP_CLIPS = 86_400.0  # seconds a finished clip's record is kept
POLL = 0.25  # seconds between looks at a job that a waiting clip waits for
HANDOFF_FOR = 30.0  # seconds a starting job gives the clips waiting then, so a stream of clips can't hold the queue
RETRYABLE = (503, 429, 409)
AHEAD_BATCH = 3  # clips a person may have asked ahead and waiting: one sheet's sentences
CHILD_TARGET = "folivox.ui.cliplane:_child"  # "module:function" the PyTorch child runs (tests swap it)

Route = Literal["cloud", "render_server", "own_server", "wait_other", "child"]
Reason = Literal["fragment", "loading", "other_reader", "line"]


def voice_stamp(path: Path, transcript: str = "") -> str:
    """Part of a clip's identity for a voice sample: what the recording holds and its transcript, as a render's take key
    has them (tts.voice.Voice.id). A clip or transcript replaced under the same voice id is a new voice, even when the
    file keeps its size and time stamp."""
    import hashlib

    h = hashlib.sha1(Path(path).read_bytes())
    h.update(" ".join((transcript or "").split()).encode())
    return h.hexdigest()[:16]


@dataclass
class ClipRequest:
    pid: str
    book_id: str
    word: str
    say: str | None
    opts: RenderOptions
    voice_id: str
    voice_stamp: str  # voice_stamp(sample, transcript), or the provider's voice id for an online reader
    book_lang: str
    tone: tuple[str, int, str, bool] | None = None  # a sentence, a tag's place in it, the tag, with it or without
    plain: bool = False  # `word` is a sentence said as it is written: no lexicon, never "heard" (a clip check's test)
    context: str | None = None  # a passage of the book, said with `word` as `say` (Hear it in the book)
    ahead: bool = False  # asked before it is pressed: cancels nothing, is never cancelled by a press, waits behind
    #                      everyone's pressed clips and for any render (never shares its server, never at a hand-over)


@dataclass(frozen=True)
class Prepared:
    key: str
    text: ClipText
    family: str | None
    spec: native.Spec | None
    cached: Path | None


@dataclass(eq=False)
class Clip:
    id: str
    pid: str
    book_id: str
    word: str
    as_written: bool
    state: Literal["waiting", "making", "done", "error", "cancelled"] = "waiting"
    reason: Reason | None = None
    seconds: int | None = None
    path: Path | None = None
    error: str | None = None
    usd: float = 0.0
    created: float = 0.0
    cached: bool = False  # it was made before: nothing was made for it, nothing is held or counted
    done: threading.Event = field(default_factory=threading.Event)


@dataclass(eq=False)
class _Item:
    clip: Clip
    req: ClipRequest
    prep: Prepared
    online: bool


class ClipError(RuntimeError):
    """A clip that cannot be made; the message is what the person reads."""


class AheadSkipped(RuntimeError):
    """A clip asked ahead that isn't asked: the person already has a sheet's batch waiting."""


class NotReady(RuntimeError):
    """The reader's runtime isn't set up on this computer; the cause is logged, and the route says it plainly."""


class _Reroute(Exception):
    """The route this attempt took is gone (the render's server stopped, the render ended): choose again."""


def route(spec: native.Spec | None, online: bool, busy: bool, registered: bool, share: str) -> Route:
    """Where a clip is made. ``busy``: a job holds the GPU; ``registered``: a server for this spec is running (a
    render's). Without sharing, a clip never goes near a busy GPU."""
    if online:
        return "cloud"
    if spec is None:
        return "wait_other" if busy else "child"
    if busy:
        return "render_server" if registered and share != "never" else "wait_other"
    return "own_server"


def synthesize_native(server, family: str, text: str, voice, seed: int, speed: float, refs: Path):
    """One clip from an audio.cpp server (a started one, or a render's through ``native.Remote``): the same request a
    render sends. ``refs``: where a Fish reference recording is kept."""
    fish_family = family in native.FISH_FAMILIES
    if fish_family:
        from folivox.tts import fish

        ref = fish.to_reference_wav(voice.wav, Path(refs) / f"{voice.id}.wav")
    else:  # CosyVoice 3 at 24 kHz, VoxCPM2 at 44.1 kHz
        ref = native.reference_wav(voice, REFERENCE_RATES.get(family, 24000))
    audio, sr = server.speech(text, ref, voice.transcript, seed, synth_timeout(len(text)))
    if not fish_family:
        audio = native.change_speed(audio, sr, speed)
    return audio, sr


# the reference clip each native family expects, as its engine resamples it (native.NativeReader.reference_rate)
REFERENCE_RATES = {"cosyvoice3": 24000, voxcpm2.FAMILY: voxcpm2.REFERENCE_RATE}


def _message(e: Exception) -> str:
    """What the person reads for a clip that failed: one of our own strings. The cause goes to the log only."""
    if isinstance(e, ClipError):
        return str(e)  # always one of the strings above
    diag.event("clip failed", level=40, exc_info=(type(e), e, e.__traceback__), error=str(e))
    if isinstance(e, native.Refused) and e.status in RETRYABLE:
        return BUSY
    return FAILED


class ClipLane:
    def __init__(self, data_dir: Path, manager, *, share: str | None = None,
                 timings: dict = clip_facts.TIMINGS,
                 synth: Callable[[ClipRequest, ClipText], tuple[np.ndarray, int, float]] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.data_dir, self.manager, self.timings = Path(data_dir), manager, timings
        self.share = share  # None: each family's own (clip_facts.share_for); a value overrides every family (tests)
        self._synth, self._clock = synth, clock
        self.cache = ClipCache(self.data_dir / "clips")
        self.on_start: Callable[[Clip], None] = lambda clip: None
        self.on_end: Callable[[Clip], None] = lambda clip: None
        # the studio's licence gate (preflight.require_licence for the person): (pid, engine), raises when refused
        self.gate: Callable[[str, str], None] = lambda pid, engine: None
        self._cv = threading.Condition()  # guards everything below
        self._gpu = threading.Lock()  # held while a local clip is made and while a job starts
        self._yielding = 0  # jobs waiting for the GPU lock: the worker takes no local clip meanwhile
        self._clips: dict[str, Clip] = {}
        self._queues: dict[str, list[_Item]] = {}
        self._people: list[str] = []  # in the order they first asked: the round robin's circle
        self._last: str | None = None  # whose clip was taken last
        self._making: dict[str, _Item] = {}
        self._online_active = 0
        self._worker: threading.Thread | None = None
        self._pool: ThreadPoolExecutor | None = None
        self._closed = False
        self._closing = threading.Event()
        self._limiters: dict[tuple, object] = {}
        self._child: tuple[tuple, mp.process.BaseProcess, object] | None = None

    # -- what a clip is -------------------------------------------------------------------------------------------
    def _engine(self, opts: RenderOptions):
        """A paid reader's engine for a clip, sharing its provider's limiter with every other clip."""
        from folivox.tts import ENGINES

        engine = ENGINES.create(opts.tts, model=opts.tts_model, parallel=1, rpm=opts.tts_rpm)
        engine.limiter = self._limiters.setdefault((opts.tts, opts.tts_model, opts.tts_rpm), engine.limiter)
        return engine

    @staticmethod
    def _spec(opts: RenderOptions) -> native.Spec | None:
        from folivox.tts import builds, fish, runtime

        if runtime.cosyvoice_native(opts.tts, opts.runtime or None):
            return native.cosyvoice_spec(threads=opts.threads, **config.native_options())
        reader = engine_class(opts.tts)
        if getattr(reader, "native_family", None):  # a native-only reader (VoxCPM2), as its render starts it
            return reader.native_spec(opts.threads)
        if is_fish(opts.tts):
            build = builds.build_for(opts.tts, opts.tts_build, runtime=runtime.resolve(opts.tts, opts.runtime or None))
            if build.backend == "native":
                return fish.native_spec(build)
        return None

    def prepare(self, req: ClipRequest) -> Prepared:
        opts = req.opts
        engine = self._engine(opts) if is_cloud(opts.tts) else None
        from folivox.tts import builds, fish

        try:
            spec = None if engine is not None else self._spec(opts)
        except (native.NativeError, fish.FishError, builds.CatalogError) as e:
            diag.event("clip reader not ready", level=30, engine=opts.tts, error=str(e))
            raise NotReady(str(e)) from e
        if req.tone is not None:
            sentence, at, tag, with_tag = req.tone
            text = tone_clip_text(sentence, at, tag, with_tag, opts, engine, req.book_lang)
        elif req.plain:
            text = ClipText(req.word, req.word, req.book_lang)
        elif req.context is not None:
            text = context_clip_text(req.context, req.word, req.say, opts, engine, req.book_lang)
        else:
            text = clip_text(req.word, req.say, opts, engine, req.book_lang)
        key = self.cache.key(take_settings(opts, engine), req.voice_id, req.voice_stamp, opts.speed, text.text)
        return Prepared(key, text, spec.family if spec else None, spec, self.cache.get(key))

    # -- asking -----------------------------------------------------------------------------------------------------
    def submit(self, req: ClipRequest, prep: Prepared) -> Clip:
        """A cached clip is done at once (``on_end`` runs, ``on_start`` does not); any other joins its person's line,
        and the person's earlier waiting clip is cancelled. The licence gate runs first: a refused clip is never made,
        nor handed out from the cache."""
        self.gate(req.pid, req.opts.tts)
        clip = Clip(uuid.uuid4().hex[:12], req.pid, req.book_id, req.word,
                    not req.say and req.tone is None and not req.plain and req.context is None,
                    created=self._clock())
        self._forget()
        if prep.cached is not None:
            clip.state, clip.path, clip.cached = "done", prep.cached, True
            with self._cv:
                self._clips[clip.id] = clip
            self._notify_end(clip)
            clip.done.set()
            return clip
        item = _Item(clip, req, prep, is_cloud(req.opts.tts))
        r = self._route_now(item)
        with self._cv:
            if self._closed:
                raise ClipError(STOPPING)
            queue = self._queues.setdefault(req.pid, [])
            same = next((x for x in (*queue, self._making.get(req.pid)) if x is not None and x.prep.key == prep.key
                         and x.clip.state in ("waiting", "making")), None)
            if same is not None:  # the same clip, waiting or being made: joined, never made twice
                superseded = self._promote_locked(same) if not req.ahead and same.req.ahead else []
                joined = same.clip
            elif req.ahead:  # behind everything the person waits for; one sheet's batch at a time
                sheet = (req.book_id, req.word.lower())
                if sum(1 for x in queue if x.req.ahead and (x.req.book_id, x.req.word.lower()) == sheet) \
                        >= AHEAD_BATCH:
                    raise AheadSkipped()
                superseded = [self._cancel_locked(old) for old in queue[:]
                              if old.req.ahead and (old.req.book_id, old.req.word.lower()) != sheet]
                queue.append(item)
            else:  # in front of the clips asked ahead; an earlier pressed clip still waiting goes
                superseded = [self._cancel_locked(old) for old in queue[:] if not old.req.ahead]
                queue.insert(next((i for i, x in enumerate(queue) if x.req.ahead), len(queue)), item)
            if same is not None:
                if superseded or same.clip.state == "waiting":
                    self._describe(same, r)
                self._cv.notify_all()
            else:
                if req.pid not in self._people:
                    self._people.append(req.pid)
                self._clips[clip.id] = clip
                self._describe(item, r)
                joined = clip
            if self._worker is None:
                self._worker = threading.Thread(target=self._run, daemon=True, name="folivox-clip-lane")
                self._worker.start()
            self._cv.notify_all()
        for old in superseded:
            self._announce(old)
        return joined

    def _promote_locked(self, item: _Item) -> list[Clip]:
        """A clip asked ahead that the person has now pressed: it is pressed from now on, in front of the clips asked
        ahead, and an earlier pressed clip still waiting goes (call with the lock held; announce what it returns)."""
        item.req = replace(item.req, ahead=False)
        queue = self._queues.get(item.clip.pid, [])
        if item not in queue:
            return []
        queue.remove(item)
        superseded = [self._cancel_locked(old) for old in queue[:] if not old.req.ahead]
        queue.insert(next((i for i, x in enumerate(queue) if x.req.ahead), len(queue)), item)
        return superseded

    def get(self, clip_id: str) -> Clip | None:
        self._forget()
        with self._cv:
            return self._clips.get(clip_id)

    def cancel(self, clip_id: str) -> Clip | None:
        """Cancel a waiting clip; a clip in any other state is returned as it is."""
        with self._cv:
            clip = self._clips.get(clip_id)
            item = next((i for i in self._queues.get(clip.pid, ()) if i.clip is clip), None) if clip else None
            cancelled = self._cancel_locked(item) if item is not None else None
        if cancelled is not None:
            self._announce(cancelled)
        return clip

    def _cancel_locked(self, item: _Item) -> Clip:
        """A waiting clip leaves the queue and is cancelled in one step, so the worker never takes a clip that is
        cancelled (call with the lock held; follow with :meth:`_announce`)."""
        item.clip.state = "cancelled"
        self._queues[item.clip.pid].remove(item)
        self._cv.notify_all()
        return item.clip

    def _announce(self, clip: Clip) -> None:
        self._notify_end(clip)
        clip.done.set()

    def _forget(self) -> None:
        now = self._clock()
        with self._cv:
            for cid in [c.id for c in self._clips.values() if c.done.is_set() and now - c.created > KEEP_CLIPS]:
                del self._clips[cid]

    # -- how long, and why -------------------------------------------------------------------------------------------
    def _share(self, family: str | None) -> str:
        return clip_facts.share_for(family) if self.share is None else self.share

    def _timing(self, family: str | None) -> clip_facts.Timing:
        return self.timings.get(family) or clip_facts.DEFAULT

    def _remaining(self) -> int | None:
        """Seconds the running render has left, from its own pace; None until it has done something."""
        for job in (getattr(self.manager, "current", None), getattr(self.manager, "gen_current", None)):
            if job is None or getattr(job, "state", "running") != "running":
                continue
            events = getattr(job, "events", None)
            if not events or not job.done_chars or not job.total_chars:
                return None
            elapsed = time.time() - events[0]["t"]
            return max(0, round(elapsed * (job.total_chars - job.done_chars) / job.done_chars))
        return None

    def _ahead(self, pid: str, pressed: bool = False) -> int:
        """Other people's local clips that come first: those being made, and those of the people the round robin
        reaches before this one (for a pressed clip, not their clips asked ahead, which it goes before)."""
        n = len(self._people)
        start = (self._people.index(self._last) + 1) if self._last in self._people else 0
        order = [self._people[(start + i) % n] for i in range(n)]
        before = order[:order.index(pid)] if pid in order else order
        queued = sum(1 for p in before for i in self._queues.get(p, ()) if not i.online
                     and not (pressed and i.req.ahead))
        return queued + sum(1 for p, i in self._making.items() if p != pid and not i.online)

    def _describe(self, item: _Item, r: Route, queued: bool = True) -> None:
        """Set what the person is told about the wait (call with the lock held). A clip being taken has nobody ahead."""
        t = self._timing(item.prep.family)
        reason: Reason | None
        seconds: float | None = None
        ahead = self._ahead(item.clip.pid, not item.req.ahead) if queued else 0
        if r == "wait_other":
            reason, seconds = "other_reader", self._remaining()
        elif r == "cloud":
            reason = None
        elif ahead:
            reason, seconds = "line", ahead * t.clip_s
        elif r == "render_server":
            reason, seconds = "fragment", t.fragment_s + t.clip_s
        else:
            warm = native.running(item.prep.spec) if r == "own_server" else self._child_alive()
            reason, seconds = (None, None) if warm else ("loading", t.load_s + t.clip_s)
        item.clip.reason = reason
        item.clip.seconds = None if seconds is None else round(seconds)

    def _route_now(self, item: _Item) -> Route:
        spec = item.prep.spec
        busy = bool(self.manager.busy())
        registered = (spec is not None and busy and not item.online
                      and self._share(item.prep.family) != "never"
                      and native.lookup(native.spec_key(spec)) is not None)
        return route(spec, item.online, busy, registered, self._share(item.prep.family))

    # -- the worker -------------------------------------------------------------------------------------------------
    def _run(self) -> None:
        while True:
            with self._cv:
                if self._closed:
                    return
                waiting = self._candidates()
                if not waiting:
                    self._cv.wait(POLL if any(self._queues.values()) else None)
                    continue
            made = False
            for item in waiting:
                try:
                    made = self._try(item)
                except Exception as e:  # noqa: BLE001 — one bad clip fails alone; the lane lives on
                    self._end(item, "error", error=_message(e))
                    made = True
                if made:
                    break
            if not made:
                with self._cv:
                    if not self._closed:
                        self._cv.wait(POLL)  # a job that a clip waits for may end

    def _candidates(self) -> list[_Item]:
        """Each person's next clip, the person after the one served last first, clips asked ahead after every pressed
        one (call with the lock held). A person with a clip being made waits for it."""
        n = len(self._people)
        start = (self._people.index(self._last) + 1) if self._last in self._people else 0
        out = []
        for pid in (self._people[(start + i) % n] for i in range(n)):
            queue = self._queues.get(pid)
            if not queue or pid in self._making:
                continue
            if queue[0].online and self._online_active >= ONLINE_POOL:
                continue
            out.append(queue[0])
        return sorted(out, key=lambda item: item.req.ahead)

    def _try(self, item: _Item) -> bool:
        """Make the clip if it can be made now; True when it was taken."""
        hit = self.cache.get(item.prep.key)  # made meanwhile, for someone else or by a clip before it
        if hit is not None:
            with self._cv:
                if item.clip.state != "waiting" or item not in self._queues.get(item.clip.pid, ()):
                    return False
                item.clip.cached = True
            self._end(item, "done", path=hit)
            return True
        if item.online:
            with self._cv:
                if item.clip.state != "waiting" or self._closed:
                    return False
                if not self._claim(item):
                    return False
                self._online_active += 1
                self._describe(item, "cloud")
                if self._pool is None:
                    self._pool = ThreadPoolExecutor(ONLINE_POOL, thread_name_prefix="folivox-clip-online")
            self._started(item.clip)
            self._pool.submit(self._make_online, item)
            return True
        with self._gpu:  # a job starting holds this: nothing here may start a server beside its model
            with self._cv:
                if self._yielding:  # a job waits for the lock: its hand-over makes this clip, or the job goes first
                    return False
            return self._take_local(item)

    def _take_local(self, item: _Item) -> bool:
        """Make a local clip if it can be made now (call with the GPU lock held); True when it was taken."""
        with self._cv:
            if item.clip.state != "waiting" or self._closed:
                return False
        r = self._route_now(item)  # with the lock held, so a job cannot start between this and the request
        with self._cv:
            if item.clip.state != "waiting":
                return False
            if item.req.ahead and r == "render_server":  # a render is never slowed for a clip nobody pressed yet
                r = "wait_other"
            self._describe(item, r, queued=item.online or r == "wait_other")
            if r == "wait_other":
                return False
            if not self._claim(item):
                return False
        self._started(item.clip)
        self._finish(item, lambda: self._make_local(item, r))
        return True

    def _claim(self, item: _Item) -> bool:
        """The clip leaves the queue and is being made (call with the lock held); False if it is no longer queued."""
        if item not in self._queues.get(item.clip.pid, ()):
            return False
        self._queues[item.clip.pid].remove(item)
        self._making[item.clip.pid] = item
        self._last = item.clip.pid
        item.clip.state = "making"
        return True

    def _started(self, clip: Clip) -> None:
        try:
            self.on_start(clip)
        except Exception:  # noqa: BLE001 — bookkeeping must not stop the lane
            diag.event("clip start hook failed", level=40, exc_info=True, clip=clip.id)

    def _notify_end(self, clip: Clip) -> None:
        try:
            self.on_end(clip)
        except Exception:  # noqa: BLE001
            diag.event("clip end hook failed", level=40, exc_info=True, clip=clip.id)

    def _end(self, item: _Item, state: str, *, path: Path | None = None, error: str | None = None,
             usd: float = 0.0) -> None:
        clip = item.clip
        with self._cv:
            if clip.done.is_set():
                return
            clip.state, clip.path, clip.error, clip.usd = state, path, error, usd
            if item in self._queues.get(clip.pid, ()):
                self._queues[clip.pid].remove(item)
            if self._making.get(clip.pid) is item:
                del self._making[clip.pid]
            self._cv.notify_all()
        self._notify_end(clip)
        clip.done.set()

    def _finish(self, item: _Item, make: Callable[[], tuple[np.ndarray, int, float]]) -> None:
        usd = 0.0
        try:
            audio, sr, usd = make()
            if audio is None or len(audio) == 0:
                raise ClipError(FAILED)
            path = self.cache.put(item.prep.key, audio, sr)
        except Exception as e:  # noqa: BLE001 — whatever went wrong is the clip's error, never the lane's
            self._end(item, "error", error=_message(e), usd=usd)  # a provider that spoke has been paid
        else:
            self._end(item, "done", path=path, usd=usd)

    def _make_online(self, item: _Item) -> None:
        try:
            self._finish(item, lambda: self._synth_or(item, self._speak_online))
        finally:
            with self._cv:
                self._online_active -= 1
                self._cv.notify_all()

    def _synth_or(self, item: _Item, real, *args):
        if self._synth is not None:
            return self._synth(item.req, item.prep.text)
        return real(item, *args)

    # -- making a clip ----------------------------------------------------------------------------------------------
    def _make_local(self, item: _Item, r: Route):
        """Called with the GPU lock held and the clip claimed. A route that vanishes mid-way is chosen again."""
        for _ in range(3):
            try:
                return self._synth_or(item, self._speak_local, r)
            except _Reroute:
                r = self._route_now(item)
                with self._cv:
                    self._describe(item, r, queued=False)
                if r == "wait_other":
                    break
        raise ClipError(BUSY)

    def _speak_local(self, item: _Item, r: Route):
        if r == "child":
            return self._speak_child(item)
        from folivox.tts.voice import load_voice

        opts, spec = item.req.opts, item.prep.spec
        if opts.voice_wav is None:
            raise ClipError(NO_VOICE)
        voice = load_voice(opts.voice_wav, opts.voice_text)
        seed = _seed(item.prep.key, 0)
        refs = self.data_dir / "clips" / "refs"

        def send(server):
            return synthesize_native(server, spec.family, item.prep.text.text, voice, seed, opts.speed, refs)
        if r == "render_server":
            entry = native.lookup(native.spec_key(spec))
            if entry is None:
                raise _Reroute
            audio, sr = self._send_to_render(lambda: send(native.Remote(entry, spec.family)), spec.family)
            return audio, sr, 0.0
        native.drop_idle(keep=spec)  # a warm server of another reader gives the card back first
        for attempt in (0, 1):
            server = native.acquire(spec)
            try:
                audio, sr = send(server)
            except native.ServerGone:
                native.release(server, idle=0)  # a crashed server is replaced once
                if attempt:
                    raise
                continue
            except BaseException:
                native.release(server)
                raise
            native.release(server)
            return audio, sr, 0.0
        raise AssertionError("unreachable")

    def _send_to_render(self, call, family: str | None = None):
        """A request to the render's own server, which may be busy with a fragment: how that is handled is
        clip_facts.share_for(family) (measured on the real server)."""
        began = self._clock()
        while True:
            try:
                return call()
            except native.ServerGone:
                raise _Reroute from None
            except native.Refused as e:
                if self._share(family) != "retry" or e.status not in RETRYABLE:
                    raise
                if self._clock() - began >= BUSY_GIVE_UP:
                    raise ClipError(BUSY) from None
                if not self.manager.busy():
                    raise _Reroute from None  # the render ended while the clip waited
                if self._closing.wait(RETRY_EVERY):
                    raise ClipError(STOPPING) from None

    def _speak_online(self, item: _Item):
        opts = replace(item.req.opts, lang=item.req.opts.lang or item.req.book_lang)
        engine = self._engine(opts)
        work = self.data_dir / "clips" / "work" / item.clip.id
        from folivox.journal import Journal

        journal = Journal(work)
        try:
            voice, owned = _cloud_voice(engine, opts, journal, Events())
            try:
                made = engine.synthesize(item.prep.text.text, voice, _seed(item.prep.key, 0), 1.0)
            finally:
                if owned:
                    engine.release(voice)
            return made.audio, made.sample_rate, engine.spent_usd
        finally:
            journal.close()
            shutil.rmtree(work, ignore_errors=True)

    # -- a PyTorch reader: a child process that stays for a while ----------------------------------------------------
    def _child_alive(self) -> bool:
        return self._child is not None and self._child[1].is_alive()

    def _speak_child(self, item: _Item):
        opts = item.req.opts
        if opts.voice_wav is None:
            raise ClipError(NO_VOICE)
        key = (opts.tts, opts.runtime, opts.device, opts.llm, opts.threads, opts.model_dir, opts.tts_build)
        text = item.prep.text.text
        for attempt in (0, 1):  # a child that left after going idle is replaced once
            if not self._child_alive() or self._child[0] != key:
                self._stop_child()
                native.drop_idle()  # a warm native server gives the card back to the PyTorch reader first
                ctx = mp.get_context("spawn")  # never fork a process that may hold CUDA or Metal state
                parent, child_end = ctx.Pipe()
                proc = ctx.Process(target=_run_child, args=(CHILD_TARGET, opts, child_end), daemon=True,
                                   name="folivox-clip-child")
                proc.start()
                child_end.close()
                self._child = (key, proc, parent)
            conn = self._child[2]
            try:
                conn.send((text, str(opts.voice_wav), opts.voice_text, _seed(item.prep.key, 0), opts.speed))
                if not conn.poll(native.LOAD_TIMEOUT + synth_timeout(len(text))):  # the first clip waits for the load
                    self._stop_child()
                    raise ClipError(FAILED)
                reply = conn.recv()
            except (EOFError, OSError):
                self._stop_child()
                if attempt:
                    raise ClipError(FAILED) from None
                continue
            if reply[0] != "ok":
                diag.event("clip child failed", level=40, error=str(reply[1]))
                raise ClipError(FAILED)
            return reply[1], reply[2], 0.0
        raise AssertionError("unreachable")

    def _stop_child(self) -> None:
        child, self._child = self._child, None
        if child is None:
            return
        _, proc, conn = child
        with contextlib.suppress(OSError):
            conn.close()  # the child leaves its loop when the pipe closes
        proc.join(10)
        if proc.is_alive():
            proc.terminate()
            proc.join(5)

    # -- the GPU ----------------------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def handoff(self, opts: RenderOptions | None = None) -> Iterator[None]:
        """JobManager.before_start: wait for a clip in flight, make the local clips waiting now (see
        :meth:`_clips_first`), free the GPU (the lane's idle servers and its child), and keep the lane from starting
        anything until the job counts as running. When a job is running already the start is refused: nothing is made
        or stopped, and the lock is released all the same. ``opts``: the starting render's, whose own server is kept
        when it is warm (folivox.ui.warm); every other idle server is drained and stopped."""
        with self._cv:
            self._yielding += 1
        try:
            with self._gpu:
                # a render that gave the GPU back (job overlap) still runs: the card is free for the starting job
                if not getattr(self.manager, "gpu_busy", self.manager.busy)():
                    self._clips_first()
                    native.drop_idle(keep=warm.job_spec(opts))
                    self._stop_child()
                yield
        finally:
            with self._cv:
                self._yielding -= 1
                self._cv.notify_all()

    def lookahead(self, opts: RenderOptions | None) -> str:
        """Start the next queued job's server while the running job finishes on the CPU (its last fragment is kept):
        see folivox.ui.warm.prestart. Waits for a clip in flight, and starts nothing while the lane is closing."""
        spec = warm.job_spec(opts)
        if spec is None:
            return "none"
        with self._gpu:
            if self._closed:
                return "closed"
            return warm.prestart(spec)

    def _clips_first(self) -> None:
        """Called with the GPU lock held as a job starts: each person's local clip waiting at this moment is made, in
        the round robin's order, until HANDOFF_FOR seconds have passed (a clip in progress then finishes). A clip asked
        for after this moment waits for the job."""
        with self._cv:
            if self._closed:
                return
            waiting = [item for item in self._candidates() if not item.online and not item.req.ahead]
        began = self._clock()
        for item in waiting:
            if self._clock() - began >= HANDOFF_FOR:
                break
            try:
                self._take_local(item)
            except Exception as e:  # noqa: BLE001 — one bad clip fails alone; the job still starts
                self._end(item, "error", error=_message(e))

    def close(self) -> None:
        """Stop the worker, the child and the lane's servers; clips still waiting are cancelled."""
        with self._cv:
            self._closed = True
            self._closing.set()
            left = [i for q in self._queues.values() for i in q]
            self._cv.notify_all()
        for item in left:
            self._end(item, "cancelled")
        if self._worker is not None:
            self._worker.join(60)
        if self._pool is not None:
            self._pool.shutdown(wait=True)
        with self._gpu:
            self._stop_child()
            native.drop_idle()


def _run_child(target: str, opts: RenderOptions, conn) -> None:
    mod, _, fn = target.partition(":")
    getattr(importlib.import_module(mod), fn)(opts, conn)


def _child(opts: RenderOptions, conn) -> None:
    """The PyTorch child: loads the reader once, answers requests ``(text, voice wav, transcript, seed, speed)`` with
    ``("ok", audio, rate)`` or ``("error", message)``, and leaves after native.IDLE_SECONDS unused."""
    from folivox.tts.voice import load_voice

    engine = load_engine(opts, Events())
    voices: dict[tuple[str, str | None], object] = {}
    try:
        while conn.poll(native.IDLE_SECONDS):
            try:
                text, wav, transcript, seed, speed = conn.recv()
            except EOFError:
                break
            try:
                voice = voices.get((wav, transcript))
                if voice is None:
                    voice = voices[(wav, transcript)] = load_voice(wav, transcript)
                start = getattr(engine, "start", None)
                if start is not None:
                    start(voice)
                made = engine.synthesize(text, voice, seed, speed)
                conn.send(("ok", made.audio, made.sample_rate))
            except Exception as e:  # noqa: BLE001 — a failed clip must not end the child
                conn.send(("error", str(e) or type(e).__name__))
    finally:
        close = getattr(engine, "close", None)
        if close is not None:
            close()
