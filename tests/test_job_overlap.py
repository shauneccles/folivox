"""Job overlap: a render gives the GPU back when its last fragment is kept (pipeline.release_gpu), and the queue starts
the next job while it finishes its chapters on the CPU. Drama 3 (an empty card) and the same book still wait; Stop,
cancel and a crash in the finishing part each stay with their own job; FOLIVOX_JOB_OVERLAP=0 turns it off.

The studio tests run the real JobManager, JobQueue, ClipLane and spawned render processes
(tests/render_fakes.py:overlap_render) against tests/native_fakes.py, the stand-in for audiocpp_server, wired as
folivox.ui.app wires them."""
from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import sys
import time
import types
import wave
from pathlib import Path

import numpy as np
import pytest

from folivox import config, pipeline
from folivox.book import Block, BlockKind, Book, Section
from folivox.pipeline import Events, RenderOptions
from folivox.tts import native
from folivox.tts import native_setup as ns
from folivox.tts.base import TTSEngine
from folivox.ui import warm
from folivox.ui.cliplane import ClipLane
from folivox.ui.jobs import JobManager
from folivox.ui.queue import JobQueue

FAKE = Path(__file__).with_name("native_fakes.py")


def until(cond, timeout=30.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.02)


def dead(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return True
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()[0] == "Z"
    except OSError:
        return False


@pytest.fixture
def studio(tmp_path, monkeypatch):
    for k in ("FOLIVOX_RUNTIME", warm.KEEP_ENV, warm.IDLE_ENV, pipeline.OVERLAP_ENV, "FAKE_MODE", "FAKE_SECONDS",
              "TAIL_CRASH"):
        monkeypatch.delenv(k, raising=False)
    srv, model = tmp_path / "audiocpp_server", tmp_path / "m.gguf"
    srv.write_bytes(b"x")
    model.write_bytes(b"x")
    gates = tmp_path / "gates"
    gates.mkdir()
    monkeypatch.setenv("GATES", str(gates))
    monkeypatch.setenv(ns.SERVER_ENV, str(srv))
    monkeypatch.setenv("FOLIVOX_NATIVE_BACKEND", "cpu")  # the fakes are a CPU server
    monkeypatch.setenv(ns.MODEL_ENV, str(model))
    monkeypatch.setenv(ns.DIR_ENV, str(tmp_path / "native"))
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "requests.jsonl"))
    monkeypatch.setenv("FAKE_UNLOADS", str(tmp_path / "unloads.jsonl"))
    monkeypatch.setattr(native, "server_command", lambda server: [sys.executable, str(FAKE)])
    monkeypatch.setattr(native.Server, "log_tail", staticmethod(lambda n=600: ""))
    monkeypatch.setattr(warm, "_last", None)
    monkeypatch.setattr(warm, "card_mib", lambda spec: 12288.0)  # a 12 GB card
    config.load.cache_clear()
    wav = tmp_path / "ref.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\0\0" * 24000 * 6)
    real_spec = ClipLane._spec
    families = {"fish-s2": "fish_audio", "fish-drama3": "fish_drama3"}

    def spec_of(opts):
        spec = real_spec(dataclasses.replace(opts, tts="cosyvoice3"))
        family = families.get(opts.tts)
        return spec if family is None else dataclasses.replace(spec, family=family, threads=len(family))
    monkeypatch.setattr(ClipLane, "_spec", staticmethod(spec_of))

    manager = JobManager(process_target="render_fakes:overlap_render")
    queue = JobQueue(manager, tmp_path / "queue.json")
    lane = ClipLane(tmp_path / "data", manager)
    manager.before_start = lane.handoff  # as folivox.ui.app wires them
    manager.keep_warm = warm.lease
    manager.on_gpu_done = lambda job: lane.lookahead(queue.next_options())
    manager.may_overlap = warm.may_start_beside
    manager.on_gpu_free = lambda job: queue.wake()
    manager.on_done = queue.job_done

    def opts_of(entry):
        return RenderOptions(output=tmp_path / "out" / f"{entry.label}.m4b", tts=entry.payload["tts"],
                             runtime="native", voice_wav=wav, voice_text="Hello there.",
                             work_dir=tmp_path / "work" / entry.label)

    def start(entry):
        return manager.start(entry.kind, entry.book_id, Book(title=entry.label), opts_of(entry))
    queue.register("render", start)
    queue.peeks["render"] = opts_of

    def submit(label, tts="cosyvoice3", book=None):
        return queue.submit("p", "render", label, book or label, {"tts": tts})

    def job(entry):
        e = queue.get(entry.id)
        return manager.jobs.get(e.job_id) if e is not None and e.job_id else None

    def lines(name):
        p = tmp_path / name
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    s = types.SimpleNamespace(tmp_path=tmp_path, manager=manager, queue=queue, lane=lane, submit=submit, job=job,
                              open=lambda label: (gates / label).touch(), opts_of=opts_of)
    s.requests, s.unloads = (lambda: lines("requests.jsonl")), (lambda: lines("unloads.jsonl"))
    s.state = lambda entry: queue.get(entry.id).state
    yield s
    for label in ("a", "b", "c"):
        with contextlib.suppress(OSError):
            (gates / label).touch()
    queue.stop()
    for j in list(manager.jobs.values()):
        until(lambda j=j: j.state != "running", 60)
    lane.close()
    native.shutdown_all()
    config.load.cache_clear()


def kept(job) -> bool:
    return job is not None and any(e["type"] == "progress" and e["done_chars"] >= 20 for e in job.events)


# -- the next job starts while the first finishes on the CPU --------------------------------------------------------

def test_the_next_job_runs_while_the_first_finishes_its_chapters(studio):
    a, b = studio.submit("a"), studio.submit("b")
    studio.open("b")  # b's CPU part may end; a's waits
    studio.queue.start()
    until(lambda: studio.state(b) == "done" and studio.job(b).state == "done")  # the entry ends first, then its job
    ja, jb = studio.job(a), studio.job(b)
    assert ja.state == "running" and ja.gpu_released  # a is still finishing its chapters
    assert kept(jb) and jb.state == "done"
    first_b = next(e["t"] for e in jb.events if e["type"] == "fragment")
    assert first_b < time.time()
    studio.open("a")
    until(lambda: studio.state(a) == "done")
    # a gave its warm server back when it gave the GPU back: b borrowed the same one, and no process started its own
    pids = {r["pid"] for r in studio.requests()}
    assert len(studio.requests()) == 4 and len(pids) == 1
    assert studio.manager.current is jb and not studio.manager.busy()


def test_with_overlap_off_the_next_job_waits_for_the_first_to_end(studio, monkeypatch):
    monkeypatch.setenv(pipeline.OVERLAP_ENV, "0")
    a, b = studio.submit("a"), studio.submit("b")
    studio.open("b")
    studio.queue.start()
    until(lambda: kept(studio.job(a)))
    time.sleep(1.5)  # three looks of the queue
    assert studio.state(b) == "waiting" and not studio.job(a).gpu_released
    studio.open("a")
    until(lambda: studio.state(b) == "done")
    assert studio.state(a) == "done"
    ja, jb = studio.job(a), studio.job(b)
    assert ja.events[-1]["t"] <= next(e["t"] for e in jb.events if e["type"] == "fragment")


def test_two_jobs_of_the_same_book_never_overlap(studio):
    a, b = studio.submit("a"), studio.submit("b", book="a")
    studio.open("b")
    studio.queue.start()
    until(lambda: studio.job(a) is not None and studio.job(a).gpu_released)
    time.sleep(1.5)
    assert studio.state(b) == "waiting"
    studio.open("a")
    until(lambda: studio.state(b) == "done")


def test_a_drama3_job_waits_for_the_finishing_render_to_end(studio):
    a, b = studio.submit("a"), studio.submit("b", tts="fish-drama3")
    studio.open("b")
    studio.queue.start()
    until(lambda: studio.job(a) is not None and studio.job(a).gpu_released)
    time.sleep(1.5)
    assert studio.state(b) == "waiting"  # Drama 3 needs an empty card: a's process still has its CUDA context
    pid = studio.job(a).proc.pid
    studio.open("a")
    until(lambda: studio.state(b) == "done")
    assert dead(pid)
    assert [s.spec.family for s in native.servers()] == ["fish_drama3"]  # the only server on the card


def test_s2_starts_beside_a_cosyvoice_render_finishing_and_cosyvoice_gives_the_card_up(studio):
    a, b = studio.submit("a"), studio.submit("b", tts="fish-s2")
    studio.queue.start()
    until(lambda: studio.job(b) is not None)
    assert studio.job(a).state == "running"  # b started while a finishes
    until(lambda: [s.spec.family for s in native.servers()] == ["fish_audio"])  # 4.7 + 10.3 GB do not fit 12
    assert ["cosyvoice3"] in [u["model_ids"] for u in studio.unloads()]  # drained before it stopped
    studio.open("a")
    studio.open("b")
    until(lambda: studio.state(a) == "done" and studio.state(b) == "done")


# -- each job keeps its own end ---------------------------------------------------------------------------------------

def test_a_crash_in_the_finishing_part_is_reported_against_its_own_job(studio, monkeypatch):
    monkeypatch.setenv("TAIL_CRASH", "a")
    a, b = studio.submit("a"), studio.submit("b")
    studio.open("a")  # a dies at the start of its CPU part, while b runs
    studio.open("b")
    studio.queue.start()
    until(lambda: studio.state(a) != "running" and studio.state(b) == "done")
    ja, jb = studio.job(a), studio.job(b)
    assert studio.state(a) == "error" and ja.state == "error" and "crashed (exit code 3)" in ja.error
    assert jb.state == "done" and jb.error is None
    assert studio.queue.get(a.id).error == ja.error and studio.queue.get(b.id).error is None


def test_stop_works_for_the_finishing_job_and_the_running_one(studio):
    a, b = studio.submit("a"), studio.submit("b")
    studio.queue.start()
    until(lambda: kept(studio.job(b)))
    ja, jb = studio.job(a), studio.job(b)
    assert ja.state == jb.state == "running"
    studio.queue.cancel(a.id)  # the finishing one
    until(lambda: studio.state(a) == "cancelled")
    assert jb.state == "running"
    studio.queue.cancel(b.id)
    until(lambda: studio.state(b) == "cancelled")
    until(lambda: dead(ja.proc.pid) and dead(jb.proc.pid))


def test_stop_all_stops_both_processes(studio):
    studio.submit("a"), studio.submit("b")
    studio.queue.start()
    until(lambda: len(studio.manager.running_jobs()) == 2)
    jobs = studio.manager.running_jobs()
    studio.queue.stop()
    studio.manager.stop_all()
    assert all(j.state != "running" for j in jobs)
    until(lambda: all(dead(j.proc.pid) for j in jobs))


def test_a_restart_keeps_both_running_entries_to_resume_in_order(studio):
    a, b = studio.submit("a"), studio.submit("b")
    c = studio.submit("c", book="a")  # a's book: it waits for a
    studio.queue.start()
    until(lambda: len(studio.manager.running_jobs()) == 2 and kept(studio.job(b)))
    studio.queue.stop()
    studio.manager.stop_all()
    studio.queue.drain()
    saved = json.loads((studio.tmp_path / "queue.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in saved["running"]] == [a.id, b.id] and [e["id"] for e in saved["waiting"]] == [c.id]


# -- the render gives the GPU back -------------------------------------------------------------------------------------

class Tone(TTSEngine):
    name = "tone"

    def __init__(self, device="cpu", in_process=True):
        self.device, self.in_process, self.closed = device, in_process, False

    def synthesize_audio(self, text, voice, seed, speed):
        return (0.3 * np.sin(np.linspace(0, 1000, self.sample_rate // 2))).astype(np.float32), 0.0

    def close(self):
        self.closed = True


class Ears:
    def __init__(self):
        self.closed = False

    def transcribe(self, audio, sr, **_):
        assert not self.closed, "Whisper was asked after it was unloaded"
        return "hello"

    def transcribe_file(self, path):
        return "hello"

    def close(self):
        self.closed = True


class Order(Events):
    def __init__(self, engine, ears, output):
        self.engine, self.ears, self.output, self.seen = engine, ears, output, []

    def chunk_done(self, chunk, take, attempts):
        self.seen.append("fragment")

    def chapter_built(self, index, title, duration):
        self.seen.append("chapter")

    def gpu_free(self):
        self.seen.append(("gpu_free", self.engine.closed, self.ears.closed, self.output.exists()))


def render_with(tmp_path, monkeypatch, engine, **kw):
    from folivox.qa import asr as asr_mod

    ears = Ears()
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("FOLIVOX_CHAPTER_OUTBOX", raising=False)
    monkeypatch.setattr(pipeline, "load_engine", lambda opts, events: engine)
    monkeypatch.setattr(asr_mod.ASR_PROVIDERS, "create", lambda *a, **k: ears)
    config.load.cache_clear()
    wav = tmp_path / "voice.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((3000 * np.sin(np.linspace(0, 3000, 16000 * 8))).astype("<i2").tobytes())
    book = Book(title="Fables", authors=["Aesop"], lang="en",
                sections=[Section(title=t, blocks=[Block(BlockKind.PARAGRAPH, p)]) for t, p in
                          (("One", "The fox saw the grapes hanging high."), ("Two", "Sour grapes, he said."))])
    out = tmp_path / "out" / "book.m4b"
    opts = RenderOptions(output=out, tts="cosyvoice3", qa=True, qa_threshold=10.0, max_takes=1, voice_wav=wav,
                         voice_text="Hello there.", stress="none", lang="en", work_dir=tmp_path / "work", **kw)
    events = Order(engine, ears, out)
    pipeline.render(book, opts, events)
    config.load.cache_clear()
    return events.seen


def test_the_render_gives_the_gpu_back_after_its_last_fragment_before_the_chapters(tmp_path, monkeypatch):
    seen = render_with(tmp_path, monkeypatch, Tone())
    i = next(n for n, x in enumerate(seen) if isinstance(x, tuple))
    assert seen[:i] and set(seen[:i]) == {"fragment"} and seen[i + 1:] == ["chapter", "chapter"]
    assert seen[i] == ("gpu_free", True, True, False)  # engine closed, Whisper unloaded, the book not written yet


def test_an_engine_running_in_the_render_process_on_the_gpu_keeps_it(tmp_path, monkeypatch):
    seen = render_with(tmp_path, monkeypatch, Tone(device="cuda"))
    assert not [x for x in seen if isinstance(x, tuple)]  # its memory goes only with the process: no early start


def test_with_overlap_off_the_render_keeps_the_gpu_to_the_end(tmp_path, monkeypatch):
    monkeypatch.setenv(pipeline.OVERLAP_ENV, "0")
    engine = Tone()
    seen = render_with(tmp_path, monkeypatch, engine)
    assert "fragment" in seen and set(seen) == {"fragment", "chapter"} and engine.closed  # closed at the end
