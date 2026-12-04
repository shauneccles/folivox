"""A render's audio.cpp server, kept warm by the studio between jobs.

Before a render process starts, the studio starts (or finds warm) the native server for the render's engine
(:func:`lease`); the render process borrows it (folivox.tts.native.borrow): it sends its requests there and never
stops it. When the job ends the studio keeps the server for FOLIVOX_NATIVE_WARM_IDLE seconds (600 by default), so a next
job with the same reader starts without a load. A job's hand-over (ClipLane.handoff) keeps only the server of the job
that starts; every other idle server is drained and stopped first, so a warm server never holds memory a render, a clip
or another engine needs. FOLIVOX_NATIVE_KEEP_WARM=0 turns this off: each render process starts and stops its own
server, as before.

Queue lookahead (:func:`prestart`): when the running job's last fragment is kept and only its CPU work is left (chapter
finishing, the m4b), the next queued job's server is started, so a job on another engine starts warm too. The current
warm server is dropped first when both would not fit the card by their measured peaks (PEAK_MIB). Drama 3 takes the
whole card, so it is only started on an empty one. A pre-started server the next job does not use (cancelled, or the
queue reordered) is stopped by its idle timer.

A crashed warm server is found dead at the next job's start and started again there; within a job the render
process's own restart-once rule applies, as before (it starts a server of its own).
"""
from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass

from folivox import diag
from folivox.tts import native

KEEP_ENV = "FOLIVOX_NATIVE_KEEP_WARM"
IDLE_ENV = "FOLIVOX_NATIVE_WARM_IDLE"
DEFAULT_IDLE = 600.0  # seconds a job's server stays warm after the job

# Measured peaks of one server on the card, MiB (RTX 3080 Ti, audio.cpp v0.9.4; see folivox.ui.clip_facts). A family
# not here (Drama 3, which takes the whole card, or one not measured) counts as the whole card.
# VoxCPM2: measured 2026-12-03 as clip_facts measured the others (tools/perf/audiocpp/clip_queue_spike.py's measure(): the card's
# used memory every 0.2 s through a load, clips, a fragment and clips during fragments), the desktop's 2,244 included; the
# same turn measured CosyVoice 3 at 5,742. Its encoder room for a 30 s sample (tts.voxcpm2.CAPACITY) added 510 MiB to a read's
# peak on 2026-12-04 (8,236 against 7,726 at audio.cpp's default, one sampler at 0.2 s), so 6,908 + 510.
PEAK_MIB = {"cosyvoice3": 4813, "fish_audio": 10547, "voxcpm2": 7418}

# The reader a server family is, in the studio's words (the owner's Queue: "CosyVoice 3 is kept ready…").
FAMILY_LABEL = {"cosyvoice3": "CosyVoice 3", "fish_audio": "Fish S2 Pro", "fish_drama3": "Fish Drama 3",
                "voxcpm2": "VoxCPM2"}


def enabled() -> bool:
    return os.environ.get(KEEP_ENV, "1").strip().lower() not in ("0", "false", "no", "off")


def idle_seconds() -> float:
    raw = os.environ.get(IDLE_ENV, "").strip()
    try:
        return float(raw) if raw else DEFAULT_IDLE
    except ValueError:
        diag.event("bad warm idle setting", level=30, value=raw)
        return DEFAULT_IDLE


_last: tuple[object, native.Spec | None] | None = None  # the hand-over and the lease ask about the same options


def job_spec(opts) -> native.Spec | None:
    """The native server a job with these options renders on, when the studio keeps it warm; None for any other job
    (PyTorch, an online reader, a runtime that is not ready) or with warm-keeping off."""
    global _last
    if opts is None or not enabled():
        return None
    last = _last
    if last is not None and last[0] is opts:
        return last[1]
    from folivox.tts import builds, fish
    from folivox.ui.cliplane import ClipLane

    try:
        spec = ClipLane._spec(opts)
    except (native.NativeError, fish.FishError, builds.CatalogError, ValueError) as e:
        diag.event("no warm server for this job", level=20, engine=getattr(opts, "tts", None), error=str(e))
        spec = None
    _last = (opts, spec)
    return spec


@dataclass
class Lease:
    """A job's hold on its warm server; ``key`` goes to the render process, which borrows the server."""

    server: native.Server
    key: str

    def release(self) -> None:
        native.release(self.server, idle=idle_seconds())


def lease(opts, say: Callable[[str], None] = lambda detail: None) -> Lease | None:
    """Hold the warm server for a starting job, starting it (or a crashed one again) when it is not running. None when
    the job has no such server or it cannot start: the render process then starts its own, as before. ``say`` is told
    when the server has to load."""
    spec = job_spec(opts)
    if spec is None:
        return None
    if not native.running(spec):
        say(f"Loading TTS model into memory ({getattr(opts, 'tts', spec.family)})")
    try:
        server = native.acquire(spec)
    except Exception as e:  # noqa: BLE001 — the render process tries again itself and reports what fails
        diag.event("warm server not started", level=30, family=spec.family, error=str(e))
        return None
    return Lease(server, native.spec_key(spec))


def may_start_beside(opts) -> bool:
    """Job overlap (JobManager.may_overlap): whether a job with these options may start while another render's process
    finishes on the CPU. That process gave its server and Whisper back, but keeps a CUDA context until it ends, so only
    an engine whose server has a measured peak (CosyVoice 3, Fish S2) or a paid online reader starts beside it. Drama 3
    needs an empty card, and a PyTorch reader or an unmeasured one counts as the whole card: they wait for the process
    to end, as before."""
    if opts is None:
        return False
    from folivox.pipeline import is_cloud
    from folivox.tts import builds, fish
    from folivox.ui.cliplane import ClipLane

    if is_cloud(getattr(opts, "tts", "") or ""):
        return True
    try:
        spec = ClipLane._spec(opts)
    except (native.NativeError, fish.FishError, builds.CatalogError, ValueError):
        return False
    return spec is not None and spec.family in PEAK_MIB


def card_mib(spec: native.Spec) -> float | None:
    """Memory of the card ``spec`` runs on, MiB; None when unknown (not CUDA, or nvidia-smi did not say)."""
    if spec.backend != "cuda":
        return None
    from folivox.tts import native_setup

    gb = native_setup.nvidia_memory_gb(spec.device)
    return gb * 1024 if gb else None


def prestart(spec: native.Spec, card_empty: bool = False) -> str:
    """Start ``spec``'s server ahead of its job (call with the clip lane's GPU lock held, when no render or clip uses
    the GPU). ``card_empty``: no render process holds memory on the card. Returns what happened: "warm" (it runs
    already), "started", "wait" (Drama 3, or an unmeasured family, waits for an empty card), "unknown" (the card's
    memory is not known) or "failed"."""
    if native.running(spec):
        return "warm"
    others = [s for s in native.servers() if s.spec != spec]
    peak = PEAK_MIB.get(spec.family)
    if peak is None and (others or not card_empty):
        return "wait"
    total = card_mib(spec)
    if total is None:
        return "unknown"
    need = peak if peak is not None else total
    if sum(PEAK_MIB.get(s.spec.family, total) for s in others) + need > total:
        for s in others:  # drained first: a request still at it ends before it stops
            native.retire(s)
    try:
        server = native.acquire(spec)
    except Exception as e:  # noqa: BLE001 — the job starts it again itself, and says what fails
        diag.event("next job's server not started ahead", level=30, family=spec.family, error=str(e))
        return "failed"
    native.release(server, idle=idle_seconds())  # the next job takes it; if it never comes, the idle timer stops it
    diag.event("next job's server started ahead", family=spec.family)
    return "started"


def kept() -> list[dict]:
    """The warm servers nobody uses now, kept ready on the card until their idle timer stops them (Wave 2: the owner's
    Queue says so, with Free it now): ``[{engine, label, frees_in_s}]``, the one that frees first first."""
    import time

    now = time.monotonic()
    out = []
    for s in native.servers():
        until = s.idle_until
        if s.users or until is None:
            continue
        out.append({"engine": s.spec.family, "label": FAMILY_LABEL.get(s.spec.family, s.spec.family),
                    "frees_in_s": max(0, round(until - now))})
    return sorted(out, key=lambda k: k["frees_in_s"])


def free_all() -> int:
    """Free the card now (the owner's Free it now): every idle warm server is drained and stopped; returns how many.
    A server a job holds is left alone."""
    freed = native.drop_idle()
    diag.event("warm servers freed by the owner", count=freed)
    return freed
