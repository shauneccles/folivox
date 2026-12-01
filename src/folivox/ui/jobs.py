"""One render job on the GPU at a time; pipeline events are recorded for the browser. A render that gave the GPU back
finishes its chapters on the CPU while the next one runs (job overlap, see JobManager.can_start).

A real render runs in a child process: a native crash there (CUDA/cuDNN, out of memory) kills only the child,
and the server reports it to the browser instead of dying with it. Its models are freed when it exits.
"""

from __future__ import annotations

import contextlib
import multiprocessing as mp
import multiprocessing.connection  # noqa: F401 — mp.connection.wait
import os
import sys
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

from folivox.pipeline import Cancelled, CostCapReached, Events, RenderOptions

# Held while a render process is started and while one's exit status is read. Process.start() reaps every child that
# ended (multiprocessing's clean-up): with job overlap a job starts as another's process exits, and the two threads'
# waitpid calls must not race, or the ended job loses its exit code ("crashed (exit code None)").
_REAP = threading.Lock()


class UIEvents(Events):
    """Records every pipeline event as a JSON-able dict; consumers read ``events[n:]``."""

    def __init__(self, job: Job):
        self.job = job
        self.audio = self.synth = 0.0
        self.retakes = 0
        self.meters: dict = {}

    def cancelled(self) -> bool:
        return self.job.cancel_requested.is_set()

    def stage(self, name, detail=""):
        self.job.emit("stage", name=name, detail=detail or name)

    def warning(self, message):
        self.job.emit("warning", message=message)

    def plan(self, total_chars, done_chars, total_chunks, pending_chunks):
        self.job.total_chars, self.job.done_chars = total_chars, done_chars
        self.job.emit("plan", total_chars=total_chars, done_chars=done_chars, total_chunks=total_chunks,
                      pending_chunks=pending_chunks)

    def step(self, step, attempt=1, attempts=1):
        self.job.emit("step", step=step, attempt=attempt, attempts=attempts)

    def download(self, name, done_bytes, total_bytes):
        from folivox.tts.weights import DownloadMeter

        meter = self.meters.setdefault(name, DownloadMeter())
        speed, eta = meter.update(done_bytes, total_bytes, time.time())
        self.job.emit("download", name=name, done=done_bytes, total=total_bytes, speed=speed, eta=eta)

    def spend(self, chars, usd, cap):
        self.job.emit("spend", chars=chars, usd=usd, cap=cap)

    def layout(self, chapters):
        self.job.emit("layout", chapters=chapters)

    def chunk_started(self, chunk):
        self.job.emit("fragment", chapter=chunk.chapter + 1, idx=chunk.idx, key=chunk.key[:10], text=chunk.text[:90])

    def chunk_done(self, chunk, take, attempts):
        self.audio += take.duration
        self.synth += take.synth_seconds
        self.retakes += max(0, len(attempts) - 1)
        self.job.done_chars += len(chunk.source)
        self.job.emit("progress", done_chars=self.job.done_chars, total_chars=self.job.total_chars,
                      rtf=self.synth / self.audio if self.audio else 0, audio=self.audio, retakes=self.retakes,
                      chapter=chunk.chapter + 1, key=chunk.key[:10], text=chunk.text[:90], duration=take.duration,
                      score=take.score, attempts=len(attempts), chars=len(chunk.source))

    def chapter_built(self, index, title, duration):
        self.job.emit("chapter", index=index + 1, title=title, duration=duration)

    def timings(self, summary):
        self.job.emit("timings", **summary)

    def gpu_free(self):
        self.job.release_gpu()


def new_job_id() -> str:
    return uuid.uuid4().hex[:12]


class Job:
    def __init__(self, kind: str, book_id: str, opts: RenderOptions, job_id: str | None = None):
        self.id = job_id or new_job_id()
        self.kind, self.book_id, self.opts = kind, book_id, opts
        self.state = "running"  # running | done | cancelled | error
        self.result: str | None = None
        self.error: str | None = None
        self.total_chars = self.done_chars = 0
        self.events: list[dict] = []
        self.cond = threading.Condition()
        self.cancel_requested = threading.Event()
        self.proc = None  # the render child process while it runs
        # where the time went (folivox.timing): the render's own stages, then what the studio saw before it started
        self.timings: dict | None = None
        self.queue_wait: float | None = None  # seconds waiting in the studio's queue
        self.spawn: float | None = None  # seconds from starting the render process to the render's first line
        # Its render gave the GPU back (pipeline.release_gpu): only CPU work is left; the next job may start beside it
        self.gpu_released = False
        self.on_gpu_free: Callable[[], None] | None = None  # set by the JobManager that runs it

    def release_gpu(self) -> None:
        """The render (in this process) gave the GPU back."""
        if self.on_gpu_free is not None:
            self.on_gpu_free()

    def emit(self, type_: str, **data) -> None:
        with self.cond:
            if type_ == "timings":
                self.timings = data
            self.events.append({"type": type_, "t": time.time(), **data})
            self.cond.notify_all()

    def breakdown(self) -> dict | None:
        """The render's stage timings with the studio's queue wait and process start; None before it reports them."""
        if self.timings is None:
            return None
        out = {k: v for k, v in self.timings.items() if k != "started"}
        if self.queue_wait is not None:
            out["queue"] = round(self.queue_wait, 3)
        if self.spawn is not None:
            out["spawn"] = round(self.spawn, 3)
        return out

    def finish(self, state: str, type_: str, **data) -> None:
        """Set the final state and record the closing event atomically."""
        with self.cond:
            self.state = state
            self.events.append({"type": type_, "t": time.time(), **data})
            self.cond.notify_all()

    def wait_events(self, start: int, timeout: float = 15.0) -> tuple[list[dict], bool]:
        """Events from index ``start``; blocks up to ``timeout`` for new ones. Second item: no more will come."""
        with self.cond:
            if len(self.events) <= start and self.state == "running":
                self.cond.wait(timeout)
            new = self.events[start:]
            return new, self.state != "running" and start + len(new) >= len(self.events)

    def summary(self) -> dict:
        return {"id": self.id, "kind": self.kind, "book_id": self.book_id, "state": self.state,
                "result": self.result, "error": self.error, "done_chars": self.done_chars,
                "total_chars": self.total_chars, "timings": self.breakdown()}


class JobManager:
    def __init__(self, render: Callable | None = None, process_target: str = "folivox.pipeline:render"):
        self._render = render
        self._target = process_target  # "module:function" the render process runs (tests swap it)
        self.current: Job | None = None
        self.gen_current: Job | None = None  # a voice-generation job; never shown as the render job
        # Renders that gave the GPU back and finish their chapters on the CPU while `current` (a later job) runs
        self.finishing: list[Job] = []
        self.jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        # Called with a job that finished done, before its "done" event, so a page that reads the book on that event
        # finds what the hook recorded. Its failures are logged and never fail the job.
        self.on_done: Callable[[Job], None] | None = None
        # Held while a job is being started, until it counts as busy: the studio frees the GPU there (a clip's idle
        # server must be gone before a render's child loads its own). Given the render's options (None for a voice
        # job), so the server that render will use can be kept.
        self.before_start: Callable[..., AbstractContextManager[None]] = contextlib.nullcontext
        # Called in a render's thread before its process starts: the native server the studio keeps warm for it
        # (folivox.ui.warm.lease), or None. The process borrows it; the lease is released when the process has ended.
        self.keep_warm: Callable[..., object | None] = lambda opts, say: None
        # Called once per render, on a thread of its own, when its last fragment is kept and only CPU work is left:
        # the studio starts the next queued job's server then (folivox.ui.warm.prestart). Failures are logged.
        self.on_gpu_done: Callable[[Job], None] | None = None
        # Job overlap: whether a job with these options may start while other renders, which gave the GPU back, finish
        # on the CPU (folivox.ui.warm.may_start_beside); False: it waits until they have ended, as before.
        self.may_overlap: Callable[[object], bool] = lambda opts: False
        # Called (on the job's thread) when a render gave the GPU back: the queue looks for its next entry at once.
        self.on_gpu_free: Callable[[Job], None] | None = None

    def _done(self, job: Job) -> None:
        if self.on_done is None:
            return
        try:
            self.on_done(job)
        except Exception:  # noqa: BLE001 — the audio is written; a bookkeeping failure must not turn it into an error
            from folivox import diag

            diag.event("job done hook failed", level=40, exc_info=True, job=job.id)

    def busy(self) -> bool:
        """A job is running, one that finishes on the CPU included."""
        return bool(self.running_jobs())

    def gpu_busy(self) -> bool:
        """A running job holds the GPU: every job but a render that gave it back (see :meth:`can_start`)."""
        return any(not j.gpu_released for j in self.running_jobs())

    def can_start(self, book_id: str, opts=None) -> bool:
        """Whether a render of ``book_id`` may start now: nothing runs, or (job overlap, FOLIVOX_JOB_OVERLAP) only
        renders that gave the GPU back run, none of them of this book, and :attr:`may_overlap` takes these options."""
        running = self.running_jobs()
        if not running:
            return not self.busy()
        from folivox.pipeline import overlap_enabled

        if not overlap_enabled() or any(not j.gpu_released or j.book_id == book_id for j in running):
            return False
        try:
            return bool(self.may_overlap(opts))
        except Exception:  # noqa: BLE001 — not known to fit: wait for the card, as before
            return False

    def start(self, kind: str, book_id: str, book, opts: RenderOptions, job_id: str | None = None) -> Job:
        """Start a render; in a child process unless a test injected its own ``render``. ``job_id``: one from
        :func:`new_job_id`, for records written before the job can run. While renders that gave the GPU back finish
        on the CPU, it starts only when :meth:`can_start` allows it."""
        if not self.can_start(book_id, opts):  # refused before the hand-over: it must not free the GPU for nothing
            raise RuntimeError("Another job is running")
        with self.before_start(opts), self._lock:
            if not self.can_start(book_id, opts):
                raise RuntimeError("Another job is running")
            job = Job(kind, book_id, opts, job_id)
            job.on_gpu_free = lambda: self._gpu_released(job)
            self.jobs[job.id] = job
            prev = self.current
            self.finishing = [j for j in (*self.finishing, prev) if j is not None and j.state == "running"]
            self.current = job
        target = self._run if self._render is not None else self._run_process
        threading.Thread(target=target, args=(job, book), daemon=True, name=f"folivox-job-{job.id}").start()
        return job

    def _run_process(self, job: Job, book) -> None:
        try:
            self._run_process_inner(job, book)
        except Exception as e:  # noqa: BLE001 — a failure to start must not leave the job "running" forever
            if job.state == "running":
                job.error = str(e) or type(e).__name__
                job.finish("error", "error", message=job.error)
        finally:
            from folivox import memory

            memory.release()  # whatever the parent picked up (the child's models went with the child)

    def _run_process_inner(self, job: Job, book) -> None:
        lease = self.keep_warm(job.opts, lambda detail: job.emit("stage", name="model", detail=detail))
        held = [lease] if lease is not None else []

        def give_back() -> None:  # once: when the render gave the GPU back, or when its process has ended
            while held:
                held.pop().release()  # nothing of this job sends to the server any more
        try:
            self._run_child(job, book, (lease.key,) if lease is not None else (), give_back)
        finally:
            give_back()

    def _gpu_released(self, job: Job, give_back: Callable[[], None] | None = None) -> None:
        """The job's render gave the GPU back: its warm server goes back to the studio first, then the job counts as
        finishing on the CPU, and the queue is told."""
        if give_back is not None:
            give_back()
        with self._lock:
            if job.state != "running" or job.gpu_released:
                return
            job.gpu_released = True
        from folivox import diag

        diag.event("job gave the GPU back", job=job.id)
        hook = self.on_gpu_free
        if hook is not None:
            try:
                hook(job)
            except Exception:  # noqa: BLE001 — the queue also looks every half second
                diag.event("GPU free hook failed", level=40, exc_info=True, job=job.id)

    def _gpu_done(self, job: Job) -> None:
        hook = self.on_gpu_done
        if hook is None:
            return

        def run():
            try:
                hook(job)
            except Exception:  # noqa: BLE001 — a look ahead that fails costs the next job its warm start, nothing more
                from folivox import diag

                diag.event("look ahead failed", level=40, exc_info=True, job=job.id)
        threading.Thread(target=run, daemon=True, name=f"folivox-lookahead-{job.id}").start()

    def _run_child(self, job: Job, book, borrow: tuple[str, ...], give_back: Callable[[], None] | None = None) -> None:
        from folivox import diag

        ctx = mp.get_context("spawn")  # never fork a process that may hold CUDA or Metal state
        # A pipe, not a Queue: Queue.put hands the message to a feeder thread, so events sent just before a native
        # crash (os._exit, SIGSEGV) never reach the parent. Connection.send writes to the pipe synchronously.
        events, child_end = ctx.Pipe(duplex=False)
        cancel = ctx.Event()
        log = job.opts.resolved_work_dir() / "render-process.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        args = (self._target, book, job.opts, child_end, cancel, str(log), borrow)
        proc = ctx.Process(target=_child, args=args, daemon=True, name=f"folivox-render-{job.id}")
        diag.event("job started", job=job.id, kind=job.kind, options=diag.options_summary(job.opts), process=True)
        t0 = time.time()
        with _REAP:  # start() reaps other ended children: not while another job's thread reads its own exit code
            proc.start()
        job.proc = proc
        child_end.close()  # only the child holds the write end, so its death shows up as EOF
        final = None
        gpu_done = False
        while final is None:
            if job.cancel_requested.is_set():
                cancel.set()
            try:
                if not events.poll(0.5):
                    if proc.is_alive():
                        continue
                    if not events.poll(1):  # the last messages may still be in the pipe
                        break
                msg = events.recv()
            except (EOFError, OSError):
                break  # every message sent before the child died has been read
            kind, type_, data = msg
            if kind == "gpu":
                self._gpu_released(job, give_back)
            elif kind == "event":
                if type_ == "timings" and data.get("started"):
                    job.spawn = max(0.0, data["started"] - t0)
                if type_ == "plan":
                    job.total_chars, job.done_chars = data["total_chars"], data["done_chars"]
                elif type_ == "progress":
                    job.done_chars = data["done_chars"]
                job.emit(type_, **data)
                if type_ == "progress" and not gpu_done and job.total_chars and job.done_chars >= job.total_chars:
                    gpu_done = True  # the last fragment is kept: what is left (chapters, the m4b) runs on the CPU
                    self._gpu_done(job)
            else:
                final = (type_, data)
        events.close()
        self._reap(proc, 30)
        if proc.is_alive():  # a child stuck after its last message would keep the models in memory
            proc.terminate()
            self._reap(proc, 5)
        if give_back is not None and not proc.is_alive():
            give_back()  # before the job is reported ended: the next job's hand-over finds the server idle
        secs = round(time.time() - t0, 1)
        _log_timings(job)
        if final is None:
            code = proc.exitcode
            tail = _tail(log)
            job.error = (f"The render process crashed (exit code {code}). Last output: {tail}" if tail else
                         f"The render process crashed (exit code {code}).")
            diag.event("job crashed", level=40, job=job.id, exitcode=code, tail=tail, seconds=secs,
                       finishing=job.gpu_released)
            if not job.gpu_released:  # it may have died of the GPU (a cuDNN or driver fault): test CUDA again next time
                from folivox import gpu

                gpu.selftest_failed()
            print(f"folivox: {job.error}", file=sys.stderr)
            job.finish("error", "error", message=job.error)
            return
        state, data = final
        if state == "done":
            job.result = data["result"]
            diag.event("job finished", job=job.id, seconds=secs)
            self._done(job)
            job.finish("done", "done", result=job.result)
        elif state == "cancelled":
            diag.event("job cancelled", job=job.id, seconds=secs)
            job.finish("cancelled", "cancelled", **data)
        else:
            job.error = data["message"]
            diag.event("job failed", level=40, job=job.id, error=job.error, traceback=data.get("traceback"))
            job.finish("error", "error", message=job.error)

    @staticmethod
    def _reap(proc, timeout: float) -> None:
        """Wait up to ``timeout`` for the process to end, and read its exit status under _REAP."""
        if mp.connection.wait([proc.sentinel], timeout):
            with _REAP:
                proc.join()  # it has closed its end: waitpid returns as soon as it has exited

    def _run(self, job: Job, book) -> None:
        render = self._render
        if render is None:
            from folivox.pipeline import render
        from folivox import diag

        t0 = time.time()
        diag.event("job started", job=job.id, kind=job.kind, options=diag.options_summary(job.opts))
        try:
            result = render(book, job.opts, UIEvents(job))
            job.result = str(result)
            diag.event("job finished", job=job.id, seconds=round(time.time() - t0, 1))
            self._done(job)
            job.finish("done", "done", result=job.result)
        except CostCapReached as e:
            diag.event("job stopped at the spending cap", job=job.id)
            job.finish("cancelled", "cancelled", reason="cost_cap", message=str(e))
        except Cancelled:
            diag.event("job cancelled", job=job.id, seconds=round(time.time() - t0, 1))
            job.finish("cancelled", "cancelled")
        except Exception as e:  # noqa: BLE001 — report any failure to the browser
            job.error = str(e) or type(e).__name__
            diag.event("job failed", level=40, exc_info=True, job=job.id, error=job.error)
            job.finish("error", "error", message=job.error)
        finally:
            _log_timings(job)
            from folivox import memory

            memory.release()  # a paused studio should not keep the models (~20 GB) in memory

    def running_jobs(self) -> list[Job]:
        """The current render, a voice-generation job, and the renders that finish on the CPU beside them."""
        out: list[Job] = []
        for j in (self.current, self.gen_current, *self.finishing):
            if j is not None and j.state == "running" and j not in out:
                out.append(j)
        return out

    def cancel_all(self) -> None:
        """Ask every running job to stop; returns at once (safe in a signal handler)."""
        for job in self.running_jobs():
            job.cancel_requested.set()

    def stop_all(self, wait: float = 8.0) -> None:
        """Cancel every running job and, for a render process that does not stop in ``wait`` seconds, kill it:
        a studio that exits must not leave a child holding the models. The journal keeps the work resumable."""
        self.cancel_all()
        end = time.time() + wait
        for job in list(self.jobs.values()):
            while job.state == "running" and time.time() < end:
                time.sleep(0.05)
            proc = job.proc
            if proc is not None and proc.is_alive():
                proc.terminate()
                proc.join(timeout=5)

    def start_task(self, job: Job, fn: Callable[[Job], str | None], local: bool = False) -> Job:
        """Run ``fn(job)`` in a worker thread as the current voice-generation job (events and cancel as a render).
        ``local``: it uses this computer's GPU, so it starts inside the same hand-over as a render."""
        with (self.before_start(None) if local else contextlib.nullcontext()), self._lock:
            if self.busy():
                raise RuntimeError("Another job is running")
            self.jobs[job.id] = job
            self.gen_current = job

        def run():
            try:
                job.result = fn(job)
                job.finish("done", "done", result=job.result)
            except Cancelled:
                job.finish("cancelled", "cancelled")
            except Exception as e:  # noqa: BLE001 — report any failure to the browser
                job.error = str(e) or type(e).__name__
                job.finish("error", "error", message=job.error)

        threading.Thread(target=run, daemon=True, name=f"folivox-gen-{job.id}").start()
        return job


class _Sender:
    """Child side of the events pipe: ``put`` is synchronous and thread-safe."""

    def __init__(self, conn):
        self._conn, self._lock = conn, threading.Lock()

    def put(self, msg) -> None:
        with self._lock:
            self._conn.send(msg)

    def close(self) -> None:
        self._conn.close()


class _ChildJob:
    """What ``UIEvents`` needs from a job, inside the render process: events go to the parent over a pipe."""

    def __init__(self, events, cancel):
        self._events, self.cancel_requested = events, cancel
        self.total_chars = self.done_chars = 0

    def emit(self, type_: str, **data) -> None:
        self._events.put(("event", type_, data))

    def release_gpu(self) -> None:
        self._events.put(("gpu", "free", {}))


def _log_timings(job: Job) -> None:
    """One line per job in the studio's log: where its time went."""
    summary = job.breakdown()
    if summary is None:
        return
    from folivox import diag, timing

    diag.event("job timings", job=job.id, kind=job.kind, summary=timing.line(summary), timings=summary)


def _tail(path: Path, lines: int = 6, limit: int = 600) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    keep = [ln.strip() for ln in text.replace("\r", "\n").splitlines() if ln.strip()][-lines:]
    return " | ".join(keep)[-limit:]


def _child(target: str, book, opts: RenderOptions, conn, cancel, log: str, borrow: tuple[str, ...] = ()) -> None:
    """Render process entry point. Native libraries write straight to fds 1 and 2: keep them in a log the
    parent quotes if the process dies without a word. ``borrow``: spec keys of the native servers the studio started for
    this render (folivox.tts.native.borrow)."""
    events = _Sender(conn)
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    for std in (1, 2):
        os.dup2(fd, std)
    sys.stdout = open(1, "w", encoding="utf-8", errors="replace", buffering=1, closefd=False)  # noqa: SIM115
    sys.stderr = open(2, "w", encoding="utf-8", errors="replace", buffering=1, closefd=False)  # noqa: SIM115
    import importlib

    if borrow:
        from folivox.tts import native

        native.borrow(borrow)
    mod, _, fn = target.partition(":")
    try:
        render = getattr(importlib.import_module(mod), fn)
        result = render(book, opts, UIEvents(_ChildJob(events, cancel)))
        events.put(("final", "done", {"result": str(result)}))
    except CostCapReached as e:
        events.put(("final", "cancelled", {"reason": "cost_cap", "message": str(e)}))
    except Cancelled:
        events.put(("final", "cancelled", {}))
    except BaseException as e:  # noqa: BLE001 — report any failure to the parent
        import traceback

        traceback.print_exc()
        events.put(("final", "error", {"message": str(e) or type(e).__name__, "traceback": traceback.format_exc()}))
    finally:
        events.close()


def chapter_files(work_dir: Path) -> dict[int, Path]:
    d = work_dir / "chapters"
    return {int(p.stem): p for p in sorted(d.glob("*.flac")) if p.stem.isdigit()} if d.exists() else {}

