"""Warm servers: the studio keeps a render's audio.cpp server between jobs, lends it to the render process, drains a
server before it stops, and starts the next queued job's server while the running one finishes on the CPU.

These run the real JobManager, ClipLane and render processes (spawned children, tests/render_fakes.py:native_render)
against tests/native_fakes.py, the stand-in for audiocpp_server."""
from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import signal
import sys
import threading
import time
import types
import wave
from pathlib import Path

import pytest

from folivox import config
from folivox.book import Book
from folivox.pipeline import RenderOptions
from folivox.tts import native
from folivox.tts import native_setup as ns
from folivox.ui import cliplane, warm
from folivox.ui.cliplane import ClipLane
from folivox.ui.jobs import JobManager

FAKE = Path(__file__).with_name("native_fakes.py")


def until(cond, timeout=20.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.02)


def dead(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return True
    try:  # a child of this process that exited is a zombie until reaped: ask /proc where there is one
        return Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()[0] == "Z"
    except OSError:
        return False


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A studio's parts as app.py wires them, a fake engine, and helpers to run jobs and read what the fake saw."""
    for k in ("FOLIVOX_RUNTIME", warm.KEEP_ENV, warm.IDLE_ENV, "FAKE_MODE", "FAKE_SECONDS", "RENDER_GATE"):
        monkeypatch.delenv(k, raising=False)
    srv, model = tmp_path / "audiocpp_server", tmp_path / "m.gguf"
    srv.write_bytes(b"x")
    model.write_bytes(b"x")
    monkeypatch.setenv(ns.SERVER_ENV, str(srv))
    monkeypatch.setenv("FOLIVOX_NATIVE_BACKEND", "cpu")  # the fakes are a CPU server
    monkeypatch.setenv(ns.MODEL_ENV, str(model))
    monkeypatch.setenv(ns.DIR_ENV, str(tmp_path / "native"))  # the registry, shared with the render processes
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "requests.jsonl"))
    monkeypatch.setenv("FAKE_UNLOADS", str(tmp_path / "unloads.jsonl"))
    monkeypatch.setattr(native, "server_command", lambda server: [sys.executable, str(FAKE)])
    monkeypatch.setattr(native.Server, "log_tail", staticmethod(lambda n=600: ""))
    monkeypatch.setattr(native, "reference_wav", lambda voice, rate=24000: voice.wav)
    monkeypatch.setattr(warm, "_last", None)
    monkeypatch.setattr(warm, "card_mib", lambda spec: 12288.0)  # a 12 GB card
    config.load.cache_clear()
    wav = tmp_path / "ref.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\0\0" * 24000 * 6)
    # Two more readers for the hand-over and look-ahead rules: their specs are the fake's, with their families.
    real_spec = ClipLane._spec
    families = {"fish-s2": "fish_audio", "fish-drama3": "fish_drama3"}

    def spec_of(opts):
        spec = real_spec(dataclasses.replace(opts, tts="cosyvoice3"))
        family = families.get(opts.tts)
        return spec if family is None else dataclasses.replace(spec, family=family, threads=len(family))
    monkeypatch.setattr(ClipLane, "_spec", staticmethod(spec_of))

    manager = JobManager(process_target="render_fakes:native_render")
    lane = ClipLane(tmp_path / "data", manager)
    manager.before_start = lane.handoff
    manager.keep_warm = warm.lease
    looked: list[str] = []
    s = types.SimpleNamespace(tmp_path=tmp_path, manager=manager, lane=lane, looked=looked, next=None)
    manager.on_gpu_done = lambda job: looked.append(lane.lookahead(s.next))

    def opts(tts="cosyvoice3", **kw):
        return RenderOptions(output=tmp_path / "out" / "x.m4b", tts=tts, runtime="native", voice_wav=wav,
                             voice_text="Hello there.", work_dir=tmp_path / "work", **kw)

    def run(o, wait=True):
        job = manager.start("render", "b", Book(title="t"), o)
        if wait:
            until(lambda: job.state != "running", 60)
            assert job.state == "done", job.error
        return job

    def lines(name):
        p = tmp_path / name
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def server(tts="cosyvoice3"):
        return native._servers.get(warm.job_spec(opts(tts)))

    s.opts, s.run, s.server = opts, run, server
    s.requests, s.unloads = (lambda: lines("requests.jsonl")), (lambda: lines("unloads.jsonl"))
    yield s
    with contextlib.suppress(OSError):
        (tmp_path / "gate").touch()
    for job in list(manager.jobs.values()):
        until(lambda job=job: job.state != "running", 60)
    lane.close()
    native.shutdown_all()
    config.load.cache_clear()


# -- warm between jobs -------------------------------------------------------------------------------------------

def test_the_second_job_uses_the_first_job_s_server(studio):
    studio.run(studio.opts())
    s = studio.server()
    assert s is not None and s.alive() and s.users == 0  # warm and idle between the jobs
    pid = s.proc.pid
    assert native.lookup(native.spec_key(s.spec)).pid == pid
    studio.run(studio.opts())
    assert studio.server().proc.pid == pid
    # every fragment of both jobs went to the studio's server: no render process started one of its own
    assert len(studio.requests()) == 4 and {r["pid"] for r in studio.requests()} == {pid}


def test_with_warm_keeping_off_each_render_process_starts_and_stops_its_own(studio, monkeypatch):
    monkeypatch.setenv(warm.KEEP_ENV, "0")
    studio.run(studio.opts())
    studio.run(studio.opts())
    assert not native._servers
    pids = [r["pid"] for r in studio.requests()]
    assert len(set(pids)) == 2 and all(dead(p) for p in pids)


def test_the_idle_timer_stops_a_warm_server(studio, monkeypatch):
    monkeypatch.setenv(warm.IDLE_ENV, "1.5")
    studio.run(studio.opts())
    s = studio.server()
    pid = s.proc.pid
    assert not dead(pid)
    until(lambda: dead(pid), 10)
    assert not native._servers and native.lookup(native.spec_key(s.spec)) is None
    assert [u["model_ids"] for u in studio.unloads()] == [["cosyvoice3"]]  # drained, then stopped


# -- release on demand -----------------------------------------------------------------------------------------------

def test_a_drama3_job_gets_the_card_from_a_warm_server(studio):
    studio.run(studio.opts())
    cv = studio.server().proc.pid
    studio.run(studio.opts("fish-drama3"))
    assert dead(cv) and [u["model_ids"] for u in studio.unloads()] == [["cosyvoice3"]]
    assert [s.spec.family for s in native.servers()] == ["fish_drama3"]  # the only server on the card


def test_a_clip_of_another_reader_gets_the_card_from_a_warm_server(studio):
    studio.run(studio.opts())
    cv = studio.server().proc.pid
    prep = studio.lane.prepare(cliplane.ClipRequest("p", "b", "Zarathustra", None, studio.opts("fish-s2"), "v1", "s",
                                                    "en"))
    clip = studio.lane.submit(cliplane.ClipRequest("p", "b", "Zarathustra", None, studio.opts("fish-s2"), "v1", "s",
                                                   "en"), prep)
    assert clip.done.wait(20) and clip.state == "done"
    assert dead(cv) and [s.spec.family for s in native.servers()] == ["fish_audio"]


# -- drain before stop -----------------------------------------------------------------------------------------------

def test_a_stop_waits_for_a_render_process_s_request_in_flight(studio, monkeypatch):
    monkeypatch.setenv("FAKE_SECONDS", "1.0")
    s = native.acquire(warm.job_spec(studio.opts()))
    native.release(s)  # idle in this process; a render process still has a request at it
    pid, got = s.proc.pid, {}

    def render_request():  # what a borrowing render process sends: straight to the port
        got["audio"] = native.speech_request(s.port, "cosyvoice3", "In flight.", studio.tmp_path / "ref.wav", "t", 1,
                                             30)
    sent = time.time()
    t = threading.Thread(target=render_request)
    t.start()
    time.sleep(0.3)
    assert native.drop_idle() == 1
    stopped = time.time()
    t.join(10)
    assert len(got["audio"][0]) > 0  # the request was answered, not cut off
    assert sent + 1.0 <= studio.unloads()[0]["t"] <= stopped  # the unload waited for it, and the stop for the unload
    assert dead(pid)


def test_a_request_longer_than_the_drain_is_finished_and_the_server_stopped_after(studio, monkeypatch):
    monkeypatch.setenv("FAKE_SECONDS", "2.0")
    monkeypatch.setattr(native, "DRAIN_SECONDS", 0.3)
    s = native.acquire(warm.job_spec(studio.opts()))
    pid = s.proc.pid
    native.release(s)
    got = {}
    t = threading.Thread(target=lambda: got.setdefault("audio", native.speech_request(
        s.port, "cosyvoice3", "In flight.", studio.tmp_path / "ref.wav", "t", 1, 30)))
    t.start()
    time.sleep(0.3)
    native.drop_idle()  # returns after the drain's bound; a background thread stops it once the request ends
    assert not dead(pid)
    t.join(10)
    assert len(got["audio"][0]) > 0
    until(lambda: dead(pid), 10)


# -- a crashed server ----------------------------------------------------------------------------------------------

def test_a_warm_server_that_crashed_between_jobs_is_started_again_for_the_next(studio):
    studio.run(studio.opts())
    old = studio.server().proc.pid
    os.kill(old, signal.SIGKILL)  # the fake server, not a GPU process
    until(lambda: dead(old))
    studio.run(studio.opts())
    new = studio.server().proc.pid
    assert new != old and not dead(new)
    assert [r["pid"] for r in studio.requests()] == [old, old, new, new]


def test_a_crash_mid_job_is_handled_by_the_render_and_the_next_job_starts_clean(studio, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "crash_once")
    monkeypatch.setenv("FAKE_MARK", str(studio.tmp_path / "crashed"))
    studio.run(studio.opts())  # the studio's server dies at the first request; the render restarts one of its own
    first = [r["pid"] for r in studio.requests()]
    studio_pid = studio.server().proc.pid if studio.server().proc else None
    assert len(set(first)) == 2 and studio_pid is None or dead(studio_pid)
    own = first[-1]
    assert dead(own)  # the render process's own server ended with it
    studio.run(studio.opts())
    new = studio.server().proc.pid
    assert not dead(new) and [r["pid"] for r in studio.requests()][len(first):] == [new, new]


# -- queue look-ahead ------------------------------------------------------------------------------------------------

def test_the_next_job_s_s2_server_starts_while_a_cosyvoice_job_finishes(studio, monkeypatch):
    monkeypatch.setenv("RENDER_GATE", str(studio.tmp_path / "gate"))
    studio.next = studio.opts("fish-s2")
    job = studio.run(studio.opts(), wait=False)
    until(lambda: studio.looked)
    assert job.state == "running" and studio.looked == ["started"]  # the first job is still on its CPU part
    families = [s.spec.family for s in native.servers()]
    assert families == ["fish_audio"]  # 4.7 + 10.3 GB do not fit 12: CosyVoice gave the card up first
    assert [u["model_ids"] for u in studio.unloads()] == [["cosyvoice3"]]
    s2 = studio.server("fish-s2").proc.pid
    (studio.tmp_path / "gate").touch()
    until(lambda: job.state != "running", 60)
    studio.run(studio.opts("fish-s2"))
    assert studio.server("fish-s2").proc.pid == s2  # the S2 job found its server warm


def test_a_drama3_next_job_waits_for_an_empty_card(studio, monkeypatch):
    monkeypatch.setenv("RENDER_GATE", str(studio.tmp_path / "gate"))
    studio.next = studio.opts("fish-drama3")
    job = studio.run(studio.opts(), wait=False)
    until(lambda: studio.looked)
    assert job.state == "running" and studio.looked == ["wait"]
    assert [s.spec.family for s in native.servers()] == ["cosyvoice3"] and not studio.unloads()


def test_a_pre_started_server_whose_job_was_cancelled_is_stopped_by_the_idle_timer(studio, monkeypatch):
    monkeypatch.setenv(warm.IDLE_ENV, "2")
    studio.next = studio.opts("fish-s2")
    studio.run(studio.opts())
    until(lambda: studio.looked)
    assert studio.looked == ["started"]
    s2 = studio.server("fish-s2")
    pid = s2.proc.pid  # the next job never comes (cancelled)
    until(lambda: dead(pid), 10)
    assert not native.servers() and native.lookup(native.spec_key(s2.spec)) is None


# -- the owner's kept-ready line (Wave 2) ------------------------------------------------------------------------

def test_kept_lists_an_idle_warm_server_with_its_time_left(studio, monkeypatch):
    monkeypatch.setenv(warm.IDLE_ENV, "300")
    assert warm.kept() == []
    studio.run(studio.opts())
    kept = warm.kept()
    assert [(k["engine"], k["label"]) for k in kept] == [("cosyvoice3", "CosyVoice 3")]
    assert warm.FAMILY_LABEL["fish_audio"] == "Fish S2 Pro"  # the studio's name for it (review M9)
    assert 290 <= kept[0]["frees_in_s"] <= 300
    s = native.acquire(studio.server().spec)  # a job holds it: no longer kept idle
    try:
        assert warm.kept() == []
    finally:
        native.release(s, idle=300)


def test_free_all_drains_and_stops(studio, monkeypatch):
    monkeypatch.setenv(warm.IDLE_ENV, "300")
    studio.run(studio.opts())
    proc = studio.server().proc
    assert warm.free_all() == 1
    until(lambda: proc.poll() is not None)
    assert studio.server() is None and warm.kept() == []
    assert warm.free_all() == 0
