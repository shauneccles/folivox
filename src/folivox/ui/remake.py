"""The automatic re-make (Wave 2, owner decision Q3): saving a respelling makes the parts it touches again.

A take's key includes its finalised text (journal.chunk_key), so a render of the same plan after a respelling makes
only the parts that read the word; the others' takes are reused. The parts a respelling touches are the planned parts
of the person's finished renders whose text has the word: the lexicon changes a part's text only where the word is.
"""
from __future__ import annotations

import asyncio
import re
import secrets
import threading
import time
from dataclasses import asdict
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox.ui import outputs
from folivox.ui.listen import journal_of
from folivox.ui.sessions import person_of


def _has(word: str):
    """The word as the lexicon matches it: whole, or with any ending after a closing ``*`` (Tolkien* = Tolkien's)."""
    if word.endswith("*") and len(word) > 1:
        return re.compile(rf"(?<!\w){re.escape(word[:-1])}\w*", re.I)
    return re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.I)


def _latest(state, pid: str, book_id: str | None = None) -> list:
    """The person's finished renders whose audio is still there, the latest per book and voice."""
    seen: dict[tuple, object] = {}
    for e in sorted(state.queue.entries(pid), key=lambda e: -e.created):
        if e.kind != "render" or e.state != "done" or e.payload.get("remake_of"):
            continue
        if book_id is not None and e.book_id != book_id:
            continue
        key = (e.book_id, e.payload.get("engine"), e.payload.get("voice"))
        if key in seen:
            continue
        rec = e.payload.get("output")
        if not rec or outputs.locate(rec, outputs.moved_dirs()) is None:
            continue
        seen[key] = e
    return list(seen.values())


def keys_with(work_dir: str | Path | None, word: str) -> tuple[list[str], int, int]:
    """The planned parts of a render's journal whose text has ``word``: (their keys, their characters, all the
    plan's characters)."""
    j = journal_of(work_dir)
    if j is None:
        return [], 0, 0
    try:
        chunks = j.chunks()
    finally:
        j.close()
    has = _has(word)
    hit = [c for c in chunks if has.search(c.source)]
    keys = list(dict.fromkeys(c.key for c in hit))
    return keys, sum(len(c.text) for c in hit), sum(len(c.text) for c in chunks)


def touched(state, pid: str, word: str, book_id: str | None = None) -> list[dict]:
    """``[{entry_id, book_id, title, keys}]``: for each of the person's finished renders (the latest per book and voice,
    its audio still there; only ``book_id``'s when given), the parts a respelling of ``word`` changes. Renders with
    none are left out. Nothing is planned or made."""
    out = []
    for e in _latest(state, pid, book_id):
        keys, _, _ = keys_with(e.payload.get("work_dir"), word)
        if keys:
            out.append({"entry_id": e.id, "book_id": e.book_id, "title": e.label, "keys": keys})
    return out


def paid(state, entry_id: str, keys: list[str]) -> float | None:
    """What making ``keys`` again costs on a paid reader, in USD: the render's own estimate, for the share of its
    characters those parts are. None on a free reader (or one whose price is not known)."""
    from folivox.ui import preflight
    from folivox.ui.capabilities import engine_caps

    e = state.queue.get(entry_id)
    if e is None:
        return None
    p = e.payload
    if not engine_caps(p["engine"]).paid:
        return None
    est = preflight.studio_env(state).estimate(e.book_id, p["engine"], list(p["chapters"]), "render",
                                               dict(p.get("options") or {}))
    if est.usd is None:
        return None
    j = journal_of(p.get("work_dir"))
    if j is None:
        return None
    try:
        chunks = j.chunks()
    finally:
        j.close()
    every = sum(len(c.text) for c in chunks)
    mine = sum(len(c.text) for c in chunks if c.key in set(keys))
    return est.usd * mine / every if every else None


# ---- the scheduler: settle, supersede, undo, cancel, a paid reader's ask --------------------------------------------

SETTLE_SECONDS = 10  # a re-make is queued this long after the last save of its word (owner decision Q3)
KEEP_ENDED = 3600  # an ended re-make's strip ("done", "stopped") is shown this long
EVERY = 0.5
LIVE = ("soon", "ask", "waiting", "running")


class Remakes:
    """Each person's re-makes: one per word at a time. A save (re)starts its word's settle; when it fires, one render
    per touched book is queued with the book's own plan, tied to its entry (``remake_of``). A paid reader's waits for
    a confirmation instead. Ticked by a thread of its own in the server (``start``); tests call ``tick``."""

    def __init__(self, state, clock=time.time):
        self.state, self.clock = state, clock
        self._lock = threading.RLock()
        self._items: dict[str, dict] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        state.remake_ended = [self._entry_ended]

    # ---- what the word route and the remake routes call ------------------------------------------------------
    def saved(self, pid: str, word: str, before: str, after: str, scope: str, book_id: str) -> dict | None:
        """A respelling was saved: the earlier re-make of this word, waiting or running, stops (its parts stay in the
        journal), and a new one settles. None when no finished book of the person reads the word."""
        from folivox.ui.capabilities import engine_caps

        now = self.clock()
        with self._lock:
            first_before, again, aside = before, False, 0
            for r in [r for r in self._items.values() if r["pid"] == pid and r["word"].lower() == word.lower()
                      and r["state"] in LIVE]:
                if r["state"] in ("soon", "ask"):
                    first_before = r["before"]
                    del self._items[r["id"]]
                    continue
                again, aside = True, self._made(r)
                r["state"], r["ended_at"] = "superseded", now
                for eid in list(r["entries"]):
                    self.state.queue.cancel(eid)
            books = touched(self.state, pid, word, book_id if scope == "book" else None)
            if not books:
                return None
            engines = {b["entry_id"]: self.state.queue.get(b["entry_id"]).payload["engine"] for b in books}
            # every re-make on a paid reader shows its price and asks first; a price not known is never free
            charged = {eid for eid, engine in engines.items() if engine_caps(engine).paid}
            costs = {b["entry_id"]: paid(self.state, b["entry_id"], b["keys"]) if b["entry_id"] in charged else None
                     for b in books}
            known = all(costs[eid] is not None for eid in charged)
            usd = sum(costs[eid] for eid in charged) if charged and known else None
            first = engines[books[0]["entry_id"]]
            # the reader by its id: the page names it, by a trait for a guest (review I1)
            engine = next((engines[e] for e in charged), first)
            r = {"id": secrets.token_hex(6), "pid": pid, "word": word, "say": after, "before": first_before,
                 "scope": scope, "book_id": book_id, "books": books, "costs": costs, "usd": usd, "engine": engine,
                 "paid": bool(charged), "charged": charged, "held": set(),
                 "due": now + SETTLE_SECONDS, "state": "ask" if charged else "soon", "entries": {},
                 "again": again, "set_aside": aside, "created": now, "ended_at": None}
            self._items[r["id"]] = r
            return self.public(r)

    def tick(self) -> None:
        """Queue every re-make whose settle is over; forget the ones that ended long ago."""
        from folivox.ui import preflight

        now = self.clock()
        with self._lock:
            for r in list(self._items.values()):
                if r["state"] == "soon" and r["due"] <= now:
                    try:
                        self._queue(r)
                    except preflight.LicenceRefused:
                        pass  # ended as an error, with why: Try again asks again once the guest accepted
                elif r["ended_at"] is not None and now - r["ended_at"] > KEEP_ENDED:
                    del self._items[r["id"]]

    def undo(self, pid: str | None, rid: str) -> None:
        """During the settle (or a paid reader's ask): the earlier respelling goes back, and nothing is queued."""
        from folivox.ui import words

        with self._lock:
            r = self._mine(pid, rid)
            if r["state"] not in ("soon", "ask"):
                raise LookupError(rid)
            owner = self.state.owners.owner_of("book", r["book_id"])
            path = words.person_file(self.state.data_dir, owner) if r["scope"] == "yours" \
                else words.book_file(self.state.data_dir, r["book_id"])
            words.set_entry(path, r["word"], r["before"])
            del self._items[rid]

    def cancel(self, pid: str | None, rid: str) -> None:
        """Stop a re-make: before it is queued it is dropped (Not now); queued or running, its renders stop and the
        books stay as they were."""
        with self._lock:
            r = self._mine(pid, rid)
            if r["state"] in ("soon", "ask"):
                del self._items[rid]
                return
            if r["state"] not in ("waiting", "running"):
                raise LookupError(rid)
            live = [eid for eid, e in r["entries"].items() if e["state"] in ("waiting", "running")]
            if r["held"] and not live:  # only held books: they never start (review N2)
                r["held"].clear()
                r["state"], r["ended_at"] = "cancelled", self.clock()
                return
            # a held book that will now never be made again (T4, U1); a second press finds nothing held and keeps what
            # the first recorded (V1)
            r["dropped"] = r.get("dropped") or bool(r["held"])
            r["held"].clear()
            r["stopping"] = True  # a held book's start that runs before the live renders stop returns (R2)
            for eid in live:
                self.state.queue.cancel(eid)

    def confirm(self, pid: str | None, rid: str) -> None:
        """A paid reader's re-make, agreed to: queued now, its price held from the allowance. Also Try again, for one
        that failed or was stopped (a paid one is then paid for again: Try again is its consent)."""
        with self._lock:
            r = self._mine(pid, rid)
            if r["state"] not in ("ask", "error", "cancelled"):
                raise LookupError(rid)
            r["entries"], r["ended_at"], r["stopping"], r["dropped"], r["why"] = {}, None, False, False, None
            self._queue(r, paid=r["paid"])

    def listing(self, pid: str | None) -> list[dict]:
        """The person's re-makes as their strip shows them (None: everyone's, for the owner)."""
        with self._lock:
            return [self.public(r) for r in sorted(self._items.values(), key=lambda r: r["created"])
                    if (pid is None or r["pid"] == pid) and r["state"] != "superseded"]

    # ---- the server's thread -------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="folivox-remakes")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(EVERY):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — the scheduler must outlive any one re-make
                from folivox import diag

                diag.event("re-make tick failed", level=40, exc_info=True)

    # ---- inside --------------------------------------------------------------------------------------------
    def _mine(self, pid: str | None, rid: str) -> dict:
        r = self._items.get(rid)
        if r is None or (pid is not None and r["pid"] != pid):
            raise LookupError(rid)
        return r

    def _queue(self, r: dict, paid: bool = False) -> None:
        """One render per touched book. The whole price is checked first and a failure takes back what was queued,
        so a confirm never leaves one book queued and paid for (review I5). A book whose re-make (or part made again)
        is still live waits for it to end (review C1)."""
        from folivox.ui import preflight
        from folivox.ui.allowance import OverAllowance

        books = [b for b in r["books"] if (o := self.state.queue.get(b["entry_id"])) is not None and o.state == "done"]
        person = self.state.people.get(r["pid"])
        for b in books:  # the licence and cast gates before anything is held or queued: a refused one queues no book
            old = self.state.queue.get(b["entry_id"])
            refused = preflight.licence_gate(person, old.payload["engine"]) \
                or preflight.cast_refusal(self.state, person, old.book_id, old.payload)
            if refused is not None:
                r["state"], r["ended_at"], r["why"] = "error", self.clock(), refused.message
                raise preflight.LicenceRefused(refused)
        if paid:
            total = sum(r["costs"].get(b["entry_id"]) or 0.0 for b in books if b["entry_id"] in r["charged"])
            person = self.state.people.get(r["pid"])
            left = self.state.ledger.left(person) if person is not None else None
            if left is not None and total > left + 1e-9:
                raise OverAllowance(left)
        queued: list[str] = []
        r["state"] = "waiting"
        try:
            for b in books:
                note = {"word": r["word"], "voice": None, "keys": list(b["keys"])}
                if self.state.when_free(b["entry_id"], lambda b=b: self._queue_book(r, b, paid, queued), note):
                    continue
                r["held"].add(b["entry_id"])
        except BaseException:
            for eid in queued:
                self.state.queue.cancel(eid)
                r["entries"].pop(eid, None)
            r["held"].clear()
            r["state"] = "ask" if paid else "error"
            raise
        if not r["entries"] and not r["held"]:
            r["state"], r["ended_at"] = "done", self.clock()

    def _queue_book(self, r: dict, b: dict, paid: bool, queued: list | None = None) -> None:
        with self._lock:
            held = b["entry_id"] in r["held"]
            r["held"].discard(b["entry_id"])
            original = self.state.queue.get(b["entry_id"])
            if r["state"] not in ("waiting", "running") or self._items.get(r["id"]) is not r or original is None \
                    or original.state != "done" or r.get("stopping") \
                    or any(x["book"] == b["entry_id"] and x["state"] in ("waiting", "running")
                           for x in r["entries"].values()):  # an older held start of a confirm rolled back (m5)
                if held:
                    self._settle(r)
                return  # stopped, superseded, gone or queued already while it waited
            charged = paid and b["entry_id"] in r["charged"]
            usd = (r["costs"].get(b["entry_id"]) or 0.0) if charged else 0.0
            new = self.state.requeue(original, {"remake_of": original.id, "remake": {
                "word": r["word"], "say": r["say"], "parts": len(b["keys"])}}, usd=usd, paid=charged)
            r["entries"][new.id] = {"book": b["entry_id"], "keys": b["keys"], "state": "waiting", "done": 0}
            if queued is not None:
                queued.append(new.id)

    def _entry_ended(self, entry, outcome: str | None = None) -> None:
        """A re-make's render ended (v2's fold calls this before it forgets the entry); ``outcome``: what the book
        made of it ("error" for a finished render that was short of a part)."""
        with self._lock:
            r = next((r for r in self._items.values() if entry.id in r["entries"]), None)
            if r is None:
                return
            e = r["entries"][entry.id]
            e["state"] = outcome or entry.state
            if e["state"] == "done":
                e["done"] = len(e["keys"])
            if r["state"] == "superseded" or r["held"] \
                    or any(x["state"] in ("waiting", "running") for x in r["entries"].values()):
                return
            ends = {x["state"] for x in r["entries"].values()}
            r["state"] = "error" if "error" in ends else "cancelled" if "cancelled" in ends or r.get("dropped") \
                else "done"  # a held book the cancel dropped was never made again (T4); a cancel that came too
            # late for the books it had, all made again, leaves it done (U1), so Try again never pays twice
            r["ended_at"] = self.clock()

    def _settle(self, r: dict) -> None:
        """A re-make with nothing live and nothing held has ended."""
        if r["state"] not in ("waiting", "running") or r["held"] \
                or any(x["state"] in ("waiting", "running") for x in r["entries"].values()):
            return
        ends = {x["state"] for x in r["entries"].values()}
        r["state"] = "error" if "error" in ends else "cancelled" if "cancelled" in ends or r.get("dropped") \
            else "done"
        r["ended_at"] = self.clock()

    def _made(self, r: dict) -> int:
        """Parts of a re-make made so far, over its renders."""
        return sum(self._progress(eid, e)[0] for eid, e in r["entries"].items())

    def _progress(self, eid: str, e: dict) -> tuple[int, int]:
        """(parts made, parts to make) of one of a re-make's renders: the new parts that read the word, as its
        journal has them once the render planned again."""
        total = len(e["keys"])
        if e["state"] not in ("waiting", "running"):
            return e["done"], total
        entry = self.state.queue.get(eid)
        if entry is None or entry.state != "running":
            return 0, total
        from folivox.ui.listen import work_dir_of

        j = journal_of(work_dir_of(self.state, entry))
        if j is None:
            return 0, total
        try:
            word = next(r["word"] for r in self._items.values() if eid in r["entries"])
            old = set(e["keys"])
            has = _has(word)
            new = [c for c in j.chunks() if has.search(c.source) and c.key not in old]
            return min(total, sum(1 for c in new if j.is_done(c.key))), total
        finally:
            j.close()

    def public(self, r: dict) -> dict:
        state = r["state"]
        done = total = 0
        position = None
        if state in ("waiting", "running"):
            entries = [self.state.queue.get(eid) for eid in r["entries"]]
            if any(e is not None and e.state == "running" for e in entries):
                state = "running"
            places = [self.state.queue.position(eid) for eid in r["entries"]]
            places = [p for p in places if p is not None]
            position = min(places) if places and state == "waiting" else None
        for eid, e in r["entries"].items():
            d, t = self._progress(eid, e)
            done, total = done + d, total + t
        if not r["entries"]:
            total = sum(len(b["keys"]) for b in r["books"])
        return {"id": r["id"], "word": r["word"], "say": r["say"], "before": r["before"], "state": state,
                "book_id": r["book_id"], "scope": r["scope"],
                "books": [{"title": b["title"], "parts": len(b["keys"]), "entry_id": b["entry_id"],
                           "book_id": b["book_id"]} for b in r["books"]],
                "due": r["due"], "left": max(0.0, round(r["due"] - self.clock(), 1)), "settle": SETTLE_SECONDS,
                "usd": r["usd"], "paid": r["paid"], "engine": r["engine"], "done": done,
                "total": total, "position": position, "again": r["again"], "set_aside": r["set_aside"],
                "entries": list(r["entries"]), "why": r.get("why")}


def routes(ApiError, state) -> list[Route]:
    def who(request: Request) -> str:
        """Each person sees and decides their own re-makes, the studio owner too (review I2): a guest's paid re-make
        is the guest's to confirm. The owner can still cancel any job in Queue."""
        return person_of(request).id

    async def listing(request: Request):
        return JSONResponse({"remakes": await asyncio.to_thread(state.remakes.listing, who(request))})

    def acting(name: str):
        async def handler(request: Request):
            from folivox.ui import preflight
            from folivox.ui.allowance import OverAllowance

            try:
                await asyncio.to_thread(getattr(state.remakes, name), who(request), request.path_params["remake_id"])
            except LookupError:
                raise ApiError("Not found", 404) from None
            except preflight.LicenceRefused as e:
                return JSONResponse({"problems": [asdict(e.problem)]}, status_code=422)
            except OverAllowance as e:
                r = state.remakes._items.get(request.path_params["remake_id"]) or {}
                return JSONResponse({"problems": [asdict(preflight.over_allowance(r.get("usd") or 0.0, e.left))]},
                                    status_code=422)
            return JSONResponse({"ok": True})
        return handler

    return [Route("/api/v2/remakes", listing),
            *(Route(f"/api/v2/remakes/{{remake_id}}/{name}", acting(name), methods=["POST"])
              for name in ("undo", "cancel", "confirm"))]
