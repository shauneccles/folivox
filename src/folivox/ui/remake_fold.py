"""The re-make machinery: one change of a book's journal at a time, a finished re-make becoming its book's download,
its chapters delivered (and tried again), and what a crash left finished at the next start. Split out of v2_routes
(review I8), so it can be tested without building every route; the routes reach it through ``state`` as before
(state.when_free, state.book_busy, state.retry_deliveries) and the queue's hooks."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

from folivox import diag
from folivox.outbox import deliver as deliver_staged
from folivox.ui import listen, outputs, preflight
from folivox.ui.allowance import OverAllowance
from folivox.ui.jobs import Job
from folivox.ui.queue import Entry

DELIVERY_RETRY_SECONDS = 600.0  # a re-make's chapters that could not be delivered are tried again this often


class RemakeFold:
    """Over the studio's ``state``. ``forget``: how a finished entry leaves the list (the routes' own);
    ``missing_cache``: the routes' cache of file checks, which a re-make taken by its book makes stale."""

    def __init__(self, state, forget: Callable[[Entry], bool], missing_cache: dict):
        self.state, self.forget, self.missing_cache = state, forget, missing_cache
        # ---- one change of a journal at a time (review C1, re-review R7) ---------------------------------------------
        # A finished render's journal is its work dir, which a book made again with the same voice shares: what changes
        # it (a re-make, a part made again, a new render) is held while another change of the same journal is live.
        self.book_lock = threading.RLock()
        self.after_book: dict[str, list] = {}  # a journal's key -> [(entry id, work, note)] waiting for it to be free
        self.starting: set[str] = set()  # journals whose change is being queued right now (outside the lock)
        # a book's entry id -> its re-makes a restart is still finishing (T5)
        self.finishing_remakes: dict[str, int] = {}
        self.retry_timer: list = []
        self.leftovers: list[Entry] = []  # re-makes a crash left ended but not folded (start)
        self.books: list[Entry] = []  # finished books, swept beside where their records say they are (start)

    def start(self) -> None:
        """Into the queue's hooks and onto ``state``; then what a restart left: the notes of what waited, the re-makes
        to finish and the books to sweep, in the background."""
        self.state.queue.ended.append(self.free_after)

        # a restart forgets what waited (it was in memory): the book says what was not made (review N3)
        for e in self.state.queue.entries(None):
            notes = e.payload.get("held")
            if notes:
                word = next((n.get("word") for n in notes if n.get("word")), "")
                voice = next((n.get("voice") for n in notes if n.get("voice")), None)
                keys = [k for n in notes if not n.get("word") for k in n.get("keys") or []]
                self.state.queue.update_payload(e, held=None, last_remake={
                    "state": "dropped", "word": word, "voice": voice, "keys": list(dict.fromkeys(keys)),
                    "at": time.time()})
                self.state.queue.save()

        self.state.book_busy, self.state.when_free = self.book_busy, self.when_free

        self.state.retry_deliveries = self.retry_deliveries

        self.state.queue.hold = self.held_render

        self.state.queue.ended.append(self.fold)

        # what a crash left (re-review R1, R4, R9, T2, T5): re-makes that ended but were not folded (killed between
        # their end and the save) are folded in the background, so the studio answers at once, and their books say
        # so until then; the temps beside each book are swept once nothing can still land from them
        self.leftovers = [e for e in self.state.queue.entries(None)
                          if e.payload.get("remake_of") and e.state in ("done", "error", "cancelled")]
        for e in self.leftovers:
            self.finishing_remakes[e.payload["remake_of"]] = self.finishing_remakes.get(e.payload["remake_of"], 0) + 1
        self.books = [e for e in self.state.queue.entries(None) if (e.payload.get("output") or {}).get("path")
                      and not e.payload.get("remake_of") and e.id not in self.finishing_remakes]
        for e in self.books:  # where each book's record says it is: quick; where an uploader moved it, below (U5)
            outputs.sweep(Path(e.payload["output"]["path"]))

        delivering = any(e.payload.get("delivery") for e in self.state.queue.entries(None))
        if self.leftovers or outputs.moved_dirs() or delivering:
            threading.Thread(target=self.after_start, daemon=True, name="folivox-remake-finish").start()

    def key_of(self, eid: str) -> str:
        """The journal a finished render's entry uses: its work dir, or the entry itself when it has none."""
        target = self.state.queue.get(eid)
        work = target.payload.get("work_dir") if target is not None else None
        return str(Path(work).expanduser().resolve()) if work else f"entry:{eid}"

    def live_on(self, key: str) -> bool:
        """Something that changes this journal is waiting or running, or a re-make of it that ended is still being
        finished (fold forgets it at its end; a restart finishes those a crash left, U4)."""
        owners = [e for e in self.state.queue.entries(None) if e.kind == "render" and e.state == "done"
                  and not e.payload.get("remake_of") and self.key_of(e.id) == key]
        for e in self.state.queue.entries(None):
            of = e.payload.get("remake_of")
            if e.kind != "render" or (e.state not in ("waiting", "running") and not of):
                continue
            if of:
                if self.key_of(of) == key:
                    return True
            elif e.payload.get("work_dir"):
                if str(Path(e.payload["work_dir"]).expanduser().resolve()) == key:
                    return True
            elif any(o.book_id == e.book_id and o.pid == e.pid for o in owners):  # its work dir is not known yet
                return True
        return False

    def book_busy(self, eid: str) -> bool:
        return self.live_on(self.key_of(eid))

    def mark_held(self, eids) -> None:
        """What waits for each book, on its entry (queue.json): a restart drops it and says so on the book (N3)."""
        for eid in set(eids):
            target = self.state.queue.get(eid)
            if target is None:
                continue
            with self.book_lock:
                notes = [n for items in self.after_book.values() for e, _, n in items if e == eid and n is not None]
            if notes or target.payload.get("held"):
                self.state.queue.update_payload(target, held=notes or None)
                self.state.queue.save()

    def record(self, eid: str, outcome: str, note: dict) -> None:
        target = self.state.queue.get(eid)
        if target is not None:
            self.state.queue.update_payload(target, last_remake={
                "state": outcome, "word": note.get("word", ""), "voice": note.get("voice"),
                "keys": list(note.get("keys") or []), "at": time.time()})

    def when_free(self, eid: str, work, note: dict | None = None) -> bool:
        """Run ``work`` now when nothing else is changing the book's journal (True), else once that has ended (False).
        The work runs outside the lock: it queues, and the queue and the re-makes take locks of their own. ``note``
        (word, voice, keys): what the book says if the work, held, can't start, or is dropped at a restart."""
        key = self.key_of(eid)
        with self.book_lock:
            if self.live_on(key) or self.after_book.get(key) or key in self.starting:
                self.after_book.setdefault(key, []).append((eid, work, note))
                held = True
            else:
                self.starting.add(key)
                held = False
        if held:
            self.mark_held([eid])
            return False
        try:
            work()
        finally:
            with self.book_lock:
                self.starting.discard(key)
            self.run_key(key)  # what arrived while this started; at once when it queued nothing, or ended (N3)
        return True

    def run_key(self, key: str) -> None:
        while True:
            with self.book_lock:
                if not self.after_book.get(key) or self.live_on(key) or key in self.starting:
                    if not self.after_book.get(key):
                        self.after_book.pop(key, None)
                    return
                eid, work, note = self.after_book[key].pop(0)
                self.starting.add(key)
            try:
                self.mark_held([eid])
                work()
            except preflight.LicenceRefused as e:  # expected: the reader's licence was not accepted meanwhile
                diag.event("held re-make not started: licence", level=30, entry=eid, why=e.problem.code)
                if note is not None:
                    self.record(eid, "error", note)
            except Exception as e:  # noqa: BLE001 — one held re-make that cannot start does not stop the next
                diag.event("held re-make not started", level=40, exc_info=True, entry=eid)
                if note is not None:  # the person was told it would follow: say it didn't (m2)
                    self.record(eid, "unpaid" if isinstance(e, OverAllowance) else "error", note)
            finally:
                with self.book_lock:
                    self.starting.discard(key)

    def run_waiting(self, eid: str) -> None:
        self.run_key(self.key_of(eid))

    def free_after(self, entry: Entry, job: Job | None) -> None:
        """A new render of a book ended: what waited for its journal runs (fold does this for re-makes)."""
        if entry.kind != "render" or entry.payload.get("remake_of"):
            return
        with self.book_lock:
            waiting = list(self.after_book)
        for key in waiting:
            self.run_key(key)

    def adopt(self, entry: Entry, target: Entry) -> bool:
        """A finished re-make becomes its book's download: only when every part of the book is in the journal; its
        file then replaces the book's where that was. False: the book stays as it was."""
        p = entry.payload
        if p.get("adopted"):  # the book took it before a restart; what is left of its end runs again (T1)
            return True
        rec = p.get("output")
        old = target.payload.get("output")
        if not rec and old and p.get("work_dir"):  # it ended, then a crash came before its record was saved (R1)
            rec = {"path": str(Path(p["work_dir"]) / "remake" / Path(old["path"]).name)}
        j = listen.journal_of(p.get("work_dir"))
        whole = j is not None
        if j is not None:
            try:
                whole = not j.pending()
            finally:
                j.close()
        if not whole or not rec:
            if rec:
                outputs.discard(Path(rec["path"]))
            return False
        new = Path(rec["path"])
        dest = (outputs.locate(old, outputs.moved_dirs()) or Path(old["path"])) if old else new
        if new != dest:
            if not new.exists() and outputs.land(dest):
                pass  # its one copy was beside the book when the crash came between the two renames (T2)
            elif not new.exists() and dest.exists() and outputs.locate(old, outputs.moved_dirs()) is None:
                pass  # it landed before a restart (R1): the file at the book's place is this re-make's
            else:
                outputs.replace(new, dest)
            rec = outputs.record(dest, seconds=rec.get("seconds"), chapters=rec.get("chapters"), now=time.time())
        self.state.queue.update_payload(target, output=rec, **{k: p[k] for k in ("work_dir", "timings") if k in p})
        self.state.queue.update_payload(entry, adopted=True)
        # at once, both: a crash now must not leave the old record against the new file (R1), nor a re-make that a
        # restart would take again and fail (T1)
        self.state.queue.save()
        with self.state.queue._lock:
            target.job_id = entry.job_id or target.job_id
        self.missing_cache.pop(target.id, None)
        return True

    def put_plan_back(self, entry: Entry, keep: bool) -> None:
        snap = entry.payload.get("plan_before")
        j = listen.journal_of(entry.payload.get("work_dir")) if snap else None
        if j is None:
            return
        try:
            rows = j.meta(f"plan_before_{snap}")
            if rows and not keep:
                j.restore_plan(rows)
            j.db.execute("DELETE FROM meta WHERE key = ?", (f"plan_before_{snap}",))
        finally:
            j.close()

    def fold(self, entry: Entry, job: Job | None) -> None:
        """A re-make or a retake has ended: when done and whole, its book's own entry takes its output (the download is
        the new version); either way it leaves the list, so the book keeps one row. Cancelled, failed or short, the
        book is as it was: its file, and its journal's plan; the book's entry says what failed (review I7). Every
        step runs whatever an earlier one raised, so a re-make always ends and nothing stays held (review N1)."""
        original = entry.payload.get("remake_of")
        if not original or entry.state not in ("done", "error", "cancelled"):
            return
        outcome = entry.state
        target = self.state.queue.get(original)
        taken = False  # the book has the re-make's file: from here nothing undoes it (re-review U2)

        def step(what: str, fn) -> None:
            nonlocal outcome
            try:
                fn()
            except Exception:  # noqa: BLE001 — the book's file and plan stay as they were
                diag.event(f"re-make end: {what} failed", level=40, exc_info=True, entry=entry.id)
                if not taken:
                    outcome = "error"

        def own_work_dir() -> None:
            if not entry.payload.get("work_dir") and target is not None and target.payload.get("work_dir"):
                self.state.queue.update_payload(entry, work_dir=target.payload["work_dir"])

        def take_over() -> None:
            nonlocal outcome, taken
            if outcome != "done":
                return
            if target is not None and self.adopt(entry, target):
                taken = True
            else:
                outcome = "error"

        step("work dir", own_work_dir)
        step("adopt", take_over)
        if outcome != "done" and entry.payload.get("output"):
            step("discard", lambda: outputs.discard(Path(entry.payload["output"]["path"])))
        box = entry.payload.get("outbox")
        if box and outcome == "done" and target is not None:  # its chapters go out once its file is the book's (R6)
            step("deliver", lambda: self.deliver_or_keep(target, box))
        if box and outcome != "done":
            step("staged", lambda: outputs.discard(Path(box["staged"])))
        step("plan", lambda: self.put_plan_back(entry, keep=outcome == "done"))

        def say() -> None:
            what = entry.payload.get("remake") or {}
            self.state.queue.update_payload(target, last_remake=None if outcome == "done" else {
                "state": outcome, "word": what.get("word", ""), "voice": what.get("voice"),
                "keys": entry.payload.get("retake_keys") or [], "at": time.time()})

        if target is not None:
            step("last re-make", say)
        for hook in getattr(self.state, "remake_ended", []):
            step("hook", lambda hook=hook: hook(entry, outcome))
        try:
            self.forget(entry)
        finally:
            self.run_waiting(original)
            self.state.queue.wake()  # a new render of the book may have waited for this (U3)

    def deliver_or_keep(self, target: Entry, box: dict) -> None:
        """Deliver a re-make's staged chapters; when that fails (a full or offline share), they stay aside, the book
        notes it, and they are tried again later: the book itself has changed and is not undone (re-review U2)."""
        try:
            deliver_staged(Path(box["staged"]), Path(box["folder"]))
        except Exception:  # noqa: BLE001 — tried again
            diag.event("re-make's chapters not delivered; tried again later", level=30, exc_info=True,
                       entry=target.id)
            self.state.queue.update_payload(target, delivery=box)
            self.state.queue.save()
            self.later()
            return
        if target.payload.get("delivery"):
            self.state.queue.update_payload(target, delivery=None)
            self.state.queue.save()

    def later(self) -> None:
        if not self.retry_timer:
            t = threading.Timer(DELIVERY_RETRY_SECONDS, self.retry_deliveries)
            t.daemon = True
            self.retry_timer.append(t)
            t.start()

    def retry_deliveries(self) -> None:
        """Every book whose re-make's chapters wait to be delivered: tried again."""
        self.retry_timer.clear()
        for e in self.state.queue.entries(None):
            box = e.payload.get("delivery")
            if box:
                self.deliver_or_keep(e, box)

    def held_render(self, e: Entry) -> bool:
        """A new render of a book waits while a re-make of it is still being finished: they share the journal (U3)."""
        if e.kind != "render" or e.payload.get("remake_of"):
            return False
        for x in self.state.queue.entries(None):
            of = x.payload.get("remake_of")
            if of and x.state in ("done", "error", "cancelled"):
                t = self.state.queue.get(of)
                if t is not None and t.book_id == e.book_id and t.pid == e.pid:
                    return True
        return False

    def finish_leftovers(self) -> None:
        for e in self.leftovers:
            original = e.payload["remake_of"]
            try:
                self.fold(e, None)
            except Exception:  # noqa: BLE001 — the next one still finishes
                diag.event("left over re-make not finished", level=40, exc_info=True, entry=e.id)
            finally:
                with self.book_lock:
                    self.finishing_remakes[original] -= 1
                    done = self.finishing_remakes[original] <= 0
                    if done:
                        self.finishing_remakes.pop(original, None)
                if done:
                    target = self.state.queue.get(original)
                    rec = target.payload.get("output") if target is not None else None
                    if rec and rec.get("path"):
                        outputs.sweep_record(rec)
                    self.run_waiting(original)

    def after_start(self) -> None:
        """In the background, so the studio answers at once (T5, U5): the left over re-makes finished, the books an
        uploader moved swept where they are now (a stat of each file in each moved folder), the chapters that could
        not be delivered tried again."""
        self.finish_leftovers()
        if outputs.moved_dirs():
            for e in self.books:
                self.sweep_moved(e)
        self.retry_deliveries()

    def sweep_moved(self, e: Entry) -> None:
        """One book swept where an uploader moved it, holding its journal as a change of it does (round 5, V2): a
        re-make of it waits for the sweep (when_free), and the sweep skips a book something is changing, whose
        landing may have its new file beside the book right now (the next start sweeps it)."""
        key = self.key_of(e.id)
        with self.book_lock:
            if self.live_on(key) or self.after_book.get(key) or key in self.starting:
                return
            self.starting.add(key)
        try:
            outputs.sweep_record(e.payload["output"])
        except Exception:  # noqa: BLE001 — the next start tries again
            diag.event("sweep beside a moved book failed", level=30, exc_info=True, entry=e.id)
        finally:
            with self.book_lock:
                self.starting.discard(key)
            self.run_key(key)  # what waited for the sweep
