"""The studio's queue: one render at a time, first come first served, waiting for a job started outside it, and
surviving a restart."""
from __future__ import annotations

import threading
import time

import pytest

from folivox.pipeline import Cancelled, RenderOptions
from folivox.ui.jobs import JobManager
from folivox.ui.queue import JobQueue, status


def until(cond, timeout=5.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.02)


class Studio:
    """A manager whose renders note their book and wait for ``go``, and a queue that starts renders on it."""

    def __init__(self, tmp_path):
        self.tmp_path, self.go, self.ran = tmp_path, threading.Event(), []
        self.manager = JobManager(self.render)
        self.queue = self.make_queue()

    def render(self, book, opts, events):
        self.ran.append(opts.output.stem)
        end = time.time() + 10
        while not self.go.wait(0.02):
            if events.cancelled():
                raise Cancelled()
            assert time.time() < end
        return opts.output

    def start(self, entry):
        return self.manager.start(entry.kind, entry.book_id, None, self.opts(entry.book_id))

    def opts(self, name):
        return RenderOptions(output=self.tmp_path / f"{name}.m4b")

    def make_queue(self):
        q = JobQueue(self.manager, self.tmp_path / "queue.json")
        q.register("render", self.start)
        return q

    def submit(self, book_id, pid="g-ann", kind="render", **payload):
        return self.queue.submit(pid, kind, f"Book {book_id}", book_id, payload)


@pytest.fixture
def studio(tmp_path):
    s = Studio(tmp_path)
    yield s
    s.go.set()
    s.queue.stop()


def test_fifo(studio):
    a, b, c = studio.submit("a"), studio.submit("b", pid="g-bob"), studio.submit("c")
    assert [studio.queue.position(e.id) for e in (a, b, c)] == [1, 2, 3]
    studio.go.set()
    studio.queue.start()
    until(lambda: all(e.state == "done" for e in studio.queue.entries(None)))
    assert studio.ran == ["a", "b", "c"]
    assert studio.queue.position(a.id) is None
    assert [e.job_id for e in (a, b, c)] == [j.id for j in studio.manager.jobs.values()]


def test_waits_for_a_job_outside_the_queue(studio):
    studio.manager.start("render", "classic", None, studio.opts("classic"))  # as /api/jobs does
    e = studio.submit("a")
    studio.queue.start()
    time.sleep(0.7)  # longer than the worker's re-check
    assert e.state == "waiting" and studio.queue.position(e.id) == 1
    studio.go.set()
    until(lambda: e.state == "done")
    assert studio.ran == ["classic", "a"]


def test_restart_keeps_waiting_and_running_entries(studio, tmp_path):
    a, b, c, d = (studio.submit(x, n=i) for i, x in enumerate("abcd"))
    studio.queue.cancel(c.id)
    studio.queue.start()
    until(lambda: a.state == "running" and a.job_id)  # the server dies with a running: its journal resumes it
    studio.queue.stop()

    again = Studio(tmp_path)  # the server starts again
    restored = again.queue.entries(None)
    assert [(e.id, e.book_id, e.pid, e.label, e.state, e.job_id, e.payload) for e in restored] == [
        (a.id, "a", "g-ann", "Book a", "waiting", None, {"n": 0}),  # first, as it was
        (b.id, "b", "g-ann", "Book b", "waiting", None, {"n": 1}), (d.id, "d", "g-ann", "Book d", "waiting", None,
                                                                    {"n": 3})]
    assert [e.created for e in restored] == [a.created, b.created, d.created]
    again.go.set()
    again.queue.start()
    until(lambda: all(e.state == "done" for e in restored))
    again.queue.stop()
    assert again.ran == ["a", "b", "d"]


def shut_down(studio):
    """What the studio's shutdown does: the worker stops, the jobs are stopped, the queue drains."""
    studio.queue.stop()
    studio.manager.cancel_all()
    until(lambda: not studio.manager.busy())
    studio.queue.drain()


def test_shutdown_keeps_a_stopped_render_with_what_it_spent(studio, tmp_path):
    studio.queue.spend_of = lambda entry, job: 0.25
    ended = []
    studio.queue.ended.append(lambda entry, job: ended.append(entry.id))
    a, b = studio.submit("a"), studio.submit("b")
    studio.queue.start()
    until(lambda: a.job_id is not None)
    shut_down(studio)
    assert ended == [] and (a.state, a.spent_usd) == ("running", 0.25)

    again = Studio(tmp_path)
    assert [(e.id, e.state, e.spent_usd) for e in again.queue.entries(None)] == [
        (a.id, "waiting", 0.25), (b.id, "waiting", 0.0)]
    again.queue.spend_of = lambda entry, job: 0.5
    done = []
    again.queue.ended.append(lambda entry, job: done.append((entry.id, entry.spent_usd)))
    again.go.set()
    again.queue.start()
    until(lambda: len(done) == 2)
    again.queue.stop()
    assert done == [(a.id, 0.75), (b.id, 0.5)]  # every run's last spend, added up


@pytest.mark.parametrize("why", ["cancelled", "voice"])
def test_shutdown_ends_what_was_cancelled_or_cannot_resume(studio, tmp_path, why):
    studio.queue.register("voice", studio.start)  # a voice made from a description is made again, not resumed
    a = studio.submit("a", kind="render" if why == "cancelled" else "voice")
    ended = []
    studio.queue.ended.append(lambda entry, job: ended.append(entry.id))
    studio.queue.start()
    until(lambda: a.job_id is not None)
    if why == "cancelled":
        studio.queue.cancel(a.id)  # the person stopped it just before the server stopped
    shut_down(studio)
    assert a.state == "cancelled" and ended == [a.id]
    assert Studio(tmp_path).queue.entries(None) == []


def test_unreadable_queue_file_starts_empty(tmp_path):
    (tmp_path / "queue.json").write_text("{not json", encoding="utf-8")
    assert Studio(tmp_path).queue.entries(None) == []


def test_unknown_kind_ends_in_error(studio):
    e = studio.submit("a", kind="voice")  # nothing registered for it yet
    studio.queue.start()
    until(lambda: e.state not in ("waiting", "running"))
    assert e.state == "error" and e.error


def test_a_start_that_fails_is_an_error_and_the_next_runs(studio):
    def broken(entry):
        raise ValueError("Unknown voice 'x'")

    studio.queue.register("preview", broken)
    bad, good = studio.submit("a", kind="preview"), studio.submit("b")
    ended = []
    studio.queue.ended.append(lambda entry, job: ended.append((entry.id, job)))
    studio.go.set()
    studio.queue.start()
    until(lambda: good.state == "done")
    assert (bad.state, bad.error) == ("error", "Unknown voice 'x'")
    assert ended[0] == (bad.id, None) and ended[1][0] == good.id and ended[1][1].id == good.job_id


def test_cancel_waiting_and_running(studio):
    a, b = studio.submit("a"), studio.submit("b")
    ended = []
    studio.queue.ended.append(lambda entry, job: ended.append(entry.id))
    studio.queue.start()
    until(lambda: a.job_id is not None)
    studio.queue.cancel(b.id)
    assert b.state == "cancelled" and ended == [b.id]
    studio.queue.cancel(a.id)  # asks the job to stop; the render sees it at its next fragment
    assert studio.manager.jobs[a.job_id].cancel_requested.is_set()


def test_drop_person(studio):
    a, b, c = studio.submit("a"), studio.submit("b", pid="g-bob"), studio.submit("c")
    studio.queue.start()
    until(lambda: a.job_id is not None)
    studio.queue.drop_person("g-ann")
    assert c.state == "cancelled" and b.state == "waiting"
    assert studio.manager.jobs[a.job_id].cancel_requested.is_set()


def test_entries_of_one_person(studio):
    a, _, c = studio.submit("a"), studio.submit("b", pid="g-bob"), studio.submit("c")
    assert [e.id for e in studio.queue.entries("g-ann")] == [a.id, c.id]
    assert len(studio.queue.entries(None)) == 3


@pytest.mark.parametrize("position,text", [(1, "Waiting for another job"), (2, "2nd in line"), (3, "3rd in line"),
                                           (4, "4th in line"), (11, "11th in line"), (12, "12th in line"),
                                           (13, "13th in line"), (21, "21st in line"), (22, "22nd in line"),
                                           (111, "111th in line"), (None, None)])
def test_status(position, text):
    assert status(position) == text
