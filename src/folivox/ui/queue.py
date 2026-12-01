"""The studio's queue: everyone's renders and previews, one at a time, first come first served.

Each entry waits until the job manager is free, including of a job started outside the queue (the classic page's
render), so nothing fails because the GPU is busy. The waiting entries are kept in queue.json, payload and all, so a
restart runs them afterwards in the same order. A render or preview that was running when the server stopped (or
died) is kept too and runs first at the next start, its journal resuming it; what each of its runs spent is recorded
on the entry (``spent_usd``), so the money settles at the sum once the entry ends. A voice made from a description
is not resumed: a new run would make (and bill) every take again.

A render that ended (done, failed or stopped) is kept too, with its plan and the record of its output, under "ended"
in queue.json until its person removes it; a restart brings it back as it was. Other kinds end and are forgotten.

How an entry becomes a job depends on its kind: each kind's start function is registered with :meth:`JobQueue.register`.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from folivox.ui.jobs import Job, JobManager

EVERY = 0.5  # seconds between the worker's checks that the manager is free

State = Literal["waiting", "running", "done", "error", "cancelled"]
RESUMABLE = ("render", "preview")  # kinds whose job resumes from its journal after a restart
KEPT = ("render",)  # kinds kept in queue.json once ended, until removed


@dataclass
class Entry:
    id: str
    pid: str
    kind: str
    label: str
    book_id: str
    created: float
    state: State = "waiting"
    job_id: str | None = None
    error: str | None = None
    payload: dict = field(default_factory=dict, repr=False)  # what the kind's start function needs; never shown
    spent_usd: float = 0.0  # what the entry's runs spent so far (each run's last spend), never shown

    def public(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k not in ("payload", "spent_usd")}



def new_id() -> str:
    return secrets.token_hex(6)


def status(position: int | None) -> str | None:
    """What a waiting entry's place in line says."""
    if position is None:
        return None
    if position == 1:
        return "Next in line"
    suffix = "th" if 10 <= position % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(position % 10, "th")
    return f"{position}{suffix} in line"


class JobQueue:
    def __init__(self, manager: JobManager, path: Path):
        self.manager, self.path = manager, Path(path)
        self._kinds: dict[str, Callable[[Entry], Job]] = {}
        # per kind: the engine options of a waiting entry (tts, build), for starting its server ahead (next_options)
        self.peeks: dict[str, Callable[[Entry], object]] = {}
        self.ended: list[Callable[[Entry, Job | None], None]] = []  # run once an entry ends; job None: never started
        self.hold: Callable[[Entry], bool] | None = None  # keeps a waiting entry waiting (a re-make being finished)
        self.spend_of: Callable[[Entry, Job], float] = lambda entry, job: 0.0  # what one run spent, in USD
        self.prestarted: str | None = None  # the waiting entry whose server was started ahead (app.look_ahead)
        self._lock = threading.Lock()
        self._entries: list[Entry] = self._load()
        now = time.time()
        self._since: dict[str, float] = {e.id: now for e in self._entries}  # waiting since (this process's start)
        self._cancel_asked: set[str] = set()  # entries cancelled while their job was being started
        self._stop_asked: set[str] = set()  # running entries someone cancelled: ended, never resumed
        self._wake, self._stop = threading.Event(), threading.Event()
        self._worker: threading.Thread | None = None

    # ---- persistence: the waiting entries, and the running ones that resume -----------------------------------
    def _load(self) -> list[Entry]:
        """The running entries first, in their order, then the waiting ones (all of them waiting), then the ended ones
        as they were."""
        try:
            d = json.loads(self.path.read_bytes().decode("utf-8"))
            kept = [Entry(**{**e, "state": "waiting", "job_id": None, "error": None})
                    for e in [*d.get("running", []), *d["waiting"]]]
            return [*kept, *(Entry(**e) for e in d.get("ended", []))]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []  # missing or unreadable: nothing waits

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".json.part")
        kept = {state: [asdict(e) for e in self._entries
                        if e.state == state and (state == "waiting" or e.kind in RESUMABLE)]
                for state in ("running", "waiting")}
        kept["ended"] = [asdict(e) for e in self._entries
                         if e.kind in KEPT and e.state in ("done", "error", "cancelled")]
        part.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)

    def save(self) -> None:
        """Save now (a payload changed that a restart must see); a failure is logged, never raised."""
        with self._lock:
            self._save_ended()

    def _save_ended(self) -> None:
        """Save after a running entry ended, so a restart does not run it again; a failure is logged, never raised:
        the entry's money must still settle."""
        try:
            self._save()
        except OSError:
            from folivox import diag

            diag.event("queue save failed", level=40, exc_info=True)

    # ---- what the routes call ----------------------------------------------------------------------------------
    def register(self, kind: str, fn: Callable[[Entry], Job]) -> None:
        self._kinds[kind] = fn

    def submit(self, pid: str, kind: str, label: str, book_id: str, payload: dict,
               entry_id: str | None = None) -> Entry:
        """Queue an entry (``entry_id``: one from :func:`new_id`, for records written before it can start). An
        entry that cannot be saved is not queued."""
        entry = Entry(id=entry_id or new_id(), pid=pid, kind=kind, label=label, book_id=book_id, created=time.time(),
                      payload=payload)
        with self._lock:
            self._entries.append(entry)
            self._since[entry.id] = entry.created
            try:
                self._save()
            except BaseException:
                self._entries.remove(entry)
                raise
        self._wake.set()
        return entry

    def get(self, entry_id: str) -> Entry | None:
        with self._lock:
            return next((e for e in self._entries if e.id == entry_id), None)

    def position(self, entry_id: str) -> int | None:
        """1 = the next to start; None when the entry is not waiting."""
        with self._lock:
            waiting = [e.id for e in self._entries if e.state == "waiting"]
        return waiting.index(entry_id) + 1 if entry_id in waiting else None

    def next_options(self):
        """The engine options of the entry that starts next (a RenderOptions with its tts and build), or None: nothing
        waits, or its kind has no peek. Used to start its server while the running job finishes."""
        return self.next_entry()[1]

    def next_entry(self):
        """The entry that starts next and its engine options (see :meth:`next_options`); (None, None): none waits."""
        with self._lock:
            entry = next((e for e in self._entries if e.state == "waiting"), None)
        return (entry, self._peek(entry)) if entry is not None else (None, None)

    def _peek(self, entry: Entry):
        peek = self.peeks.get(entry.kind)
        if peek is None:
            return None
        try:
            return peek(entry)
        except Exception:  # noqa: BLE001 — a payload that cannot say its engine just gets no head start
            return None

    def wake(self) -> None:
        """Look for the next entry now (a render gave the GPU back), not at the next half-second check."""
        self._wake.set()

    def entries(self, pid: str | None) -> list[Entry]:
        """One person's entries, oldest first; None: everyone's."""
        with self._lock:
            return [e for e in self._entries if pid is None or e.pid == pid]

    def cancel(self, entry_id: str) -> None:
        """A waiting entry ends at once; a running one's job is asked to stop and ends when it does."""
        with self._lock:
            entry = next((e for e in self._entries if e.id == entry_id), None)
            if entry is None or entry.state not in ("waiting", "running"):
                return
            if entry.state == "running":
                self._stop_asked.add(entry.id)
                job = self.manager.jobs.get(entry.job_id) if entry.job_id else None
                if job is None:
                    self._cancel_asked.add(entry.id)
                else:
                    job.cancel_requested.set()
                return
            entry.state = "cancelled"
            self._save()
        self._ended(entry, None)

    def remove(self, entry_id: str) -> bool:
        """Forget an ended entry (done, error or cancelled); False when it is still waiting or running. A kept render
        leaves queue.json too."""
        with self._lock:
            entry = next((e for e in self._entries if e.id == entry_id), None)
            if entry is None or entry.state in ("waiting", "running"):
                return False
            self._entries.remove(entry)
            self._save_ended()
            return True

    def update_payload(self, entry: Entry, **values: object) -> None:
        """Write onto an entry's payload under the lock, as a save may be reading it from another thread."""
        with self._lock:
            entry.payload.update(values)

    def drop_person(self, pid: str) -> None:
        """Cancel everything this person has waiting or running."""
        for entry in self.entries(pid):
            self.cancel(entry.id)

    def drain(self) -> None:
        """At shutdown, once the jobs are stopped (the worker is gone). A render or preview the shutdown stopped stays
        running in queue.json, with what this run spent, to run first at the next start; one whose job ended of
        itself (done, failed, stopped at its spending cap, cancelled by a person) ends now, as does any other kind."""
        kept, finished = [], []
        with self._lock:
            for entry in self._entries:
                if entry.state != "running":
                    continue
                job = self.manager.jobs.get(entry.job_id) if entry.job_id else None
                if entry.kind in RESUMABLE and entry.id not in self._stop_asked and not _capped(job):
                    kept.append((entry, job))
                elif job is not None and job.state != "running":
                    entry.state, entry.error = job.state, job.error
                    self._stop_asked.discard(entry.id)
                    finished.append((entry, job))
        for entry, job in kept:
            if job is not None:
                self._record(entry, job)
            entry.job_id = None
        with self._lock:
            self._save_ended()
        for entry, job in finished:
            self._record(entry, job)
            self._ended(entry, job)

    def job_done(self, job: Job) -> None:
        """The manager's done hook: the entry of a job that finished is done before the job's "done" event, so a page
        that reads the allowance on that event finds the money settled."""
        with self._lock:
            entry = next((e for e in self._entries if e.job_id == job.id and e.state == "running"), None)
            if entry is None:
                return  # a job started outside the queue
            entry.state = "done"
            self._stop_asked.discard(entry.id)
            self._save_ended()
        self._record(entry, job)
        self._ended(entry, job)

    # ---- the worker --------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self._worker is None:
            self._stop.clear()
            self._worker = threading.Thread(target=self._run, daemon=True, name="folivox-queue")
            self._worker.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._worker is not None:
            self._worker.join(timeout=5)
            self._worker = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._step()
            except Exception:  # noqa: BLE001 — the worker must outlive any one entry
                from folivox import diag

                diag.event("queue step failed", level=40, exc_info=True)
            self._wake.wait(EVERY)
            self._wake.clear()

    def _next_waiting(self) -> Entry | None:
        """The first waiting entry that ``hold`` does not keep waiting (asked outside the lock: it reads the queue)."""
        with self._lock:
            waiting = [e for e in self._entries if e.state == "waiting"]
        hold = self.hold
        return next((e for e in waiting if hold is None or not hold(e)), None)

    def _step(self) -> None:
        self._collect()
        if self.manager.busy():
            # Job overlap: the next entry may start while renders that gave the GPU back finish on the CPU, when it is
            # a render or preview of another book that fits beside them (JobManager.can_start); otherwise it waits.
            entry = self._next_waiting()
            can_start = getattr(self.manager, "can_start", None)
            if entry is None or entry.kind not in RESUMABLE or can_start is None \
                    or not can_start(entry.book_id, self._peek(entry)):
                return
        entry = self._next_waiting()
        if entry is None:
            return
        with self._lock:
            if entry.state != "waiting":
                return
            entry.state = "running"
            self._save()
            waited = time.time() - self._since.pop(entry.id, entry.created)
        try:
            fn = self._kinds.get(entry.kind)
            if fn is None:
                raise ValueError(f"No way to start a job of kind {entry.kind!r}")
            job = fn(entry)
            job.queue_wait = waited
        except Exception as e:  # noqa: BLE001 — the entry says why; the next one runs
            if isinstance(e, RuntimeError) and self.manager.busy():  # a classic job started first: wait again
                with self._lock:
                    self._since[entry.id] = time.time() - waited
                    entry.state = "waiting"
                    self._save()
                return
            with self._lock:
                entry.state, entry.error = "error", str(e) or type(e).__name__
                self._cancel_asked.discard(entry.id)
                self._stop_asked.discard(entry.id)
                self._save_ended()
            self._ended(entry, None)
            return
        with self._lock:
            entry.job_id = job.id
            if entry.id in self._cancel_asked:
                self._cancel_asked.discard(entry.id)
                job.cancel_requested.set()

    def _collect(self) -> None:
        """Running entries whose job has ended take its state (a done job's entry ended already, in job_done)."""
        finished = []
        with self._lock:
            for entry in self._entries:
                job = self.manager.jobs.get(entry.job_id) if entry.state == "running" and entry.job_id else None
                if job is not None and job.state != "running":
                    entry.state, entry.error = job.state, job.error
                    self._stop_asked.discard(entry.id)
                    finished.append((entry, job))
            if finished:
                self._save_ended()
        for entry, job in finished:
            self._record(entry, job)
            self._ended(entry, job)

    def _record(self, entry: Entry, job: Job) -> None:
        """A run of the entry has ended: what it spent joins what the earlier runs did."""
        try:
            entry.spent_usd += float(self.spend_of(entry, job) or 0.0)
        except Exception:  # noqa: BLE001 — bookkeeping must not stop the queue
            from folivox import diag

            diag.event("queue spend record failed", level=40, exc_info=True, entry=entry.id)

    def _ended(self, entry: Entry, job: Job | None) -> None:
        for hook in self.ended:
            try:
                hook(entry, job)
            except Exception:  # noqa: BLE001 — bookkeeping must not stop the queue
                from folivox import diag

                diag.event("queue end hook failed", level=40, exc_info=True, entry=entry.id)
        with self._lock:  # what a hook wrote on the entry (its output's record) is kept too
            self._save_ended()


def _capped(job: Job | None) -> bool:
    """The job stopped at its spending cap: it ended of itself (raise the cap and render again to go on)."""
    if job is None:
        return False
    with job.cond:
        last = job.events[-1] if job.events else {}
    return last.get("type") == "cancelled" and last.get("reason") == "cost_cap"
