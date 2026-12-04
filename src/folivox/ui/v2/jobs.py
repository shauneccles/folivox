"""Jobs through the queue, paid for from the allowance: the preflight, a submit (one per plan while it waits or
runs), each entry's record, money and output, and its routes."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import threading
import time
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from folivox import config
from folivox.audio.assemble import safe_name
from folivox.outbox import ENV as outbox_env
from folivox.pipeline import LOCAL_MAX_CHARS, RenderOptions, is_cloud
from folivox.ui import book_settings, listen, media, outputs, plain, preflight
from folivox.ui.allowance import OverAllowance
from folivox.ui.capabilities import (
    engine_caps,
    saved_voice_shared,
)
from folivox.ui.jobs import Job, new_job_id
from folivox.ui.ownership import require
from folivox.ui.people import OWNER_ID
from folivox.ui.queue import Entry, new_id, status
from folivox.ui.remake_fold import RemakeFold
from folivox.ui.sessions import person_of
from folivox.ui.v2.common import ADDED_OPTIONS, NOT_READY, NOT_STARTED, STOP_FIRST

MISSING_TTL = 30.0  # seconds an entry's "its file is gone" answer is kept (read at call time)
# the longest fragment the owner may ask for: the pipeline caps an online reader at its provider's limit, and plan_of
# a local reader at pipeline.LOCAL_MAX_CHARS
MAX_CHARS = range(50, 10001)


# What the owner's Log shows (owner render controls): the event types the classic page's log writes a line for
LOG_TYPES = frozenset({"stage", "warning", "plan", "chapter", "done", "cancelled", "error"})


def is_log(ev: dict) -> bool:
    """Whether the owner's Log shows this event: a log type, or a download that has finished."""
    if ev.get("type") == "download":
        total = ev.get("total")
        return bool(total) and (ev.get("done") or 0) >= total
    return ev.get("type") in LOG_TYPES


def owner_options(options: dict) -> dict:
    """The owner's render controls in ``options``, checked; raises ValueError with the words a 400 says."""
    def whole(value) -> bool:
        return type(value) is int

    if "takes" in options and not (whole(options["takes"]) and options["takes"] in book_settings.TAKES):
        raise ValueError("takes must be a whole number from 1 to 10")
    if "qa_level" in options and options["qa_level"] not in book_settings.QA_LEVELS:
        raise ValueError("qa_level must be low, standard or high")
    if "max_chars" in options and not (whole(options["max_chars"]) and options["max_chars"] in MAX_CHARS):
        raise ValueError("max_chars must be a whole number from 50 to 10000")
    if "tts_model" in options and not (isinstance(options["tts_model"], str) and options["tts_model"].strip()):
        raise ValueError("tts_model must be a model's id")
    return options


def build(v2: SimpleNamespace) -> SimpleNamespace:
    """This subject's routes (in v2_routes' order) and what the others use of it."""
    ApiError, state, for_guest = v2.ApiError, v2.state, v2.for_guest
    named = v2.named

    def plan_of(request: Request, body) -> preflight.Plan:
        """The plan a preflight (or a job) body describes, for the person asking; a book they cannot see is 404."""
        if not isinstance(body, dict):
            raise ApiError("The request body must be a JSON object")
        kind = body.get("kind", "render")
        if kind not in ("render", "preview"):
            raise ApiError("kind must be render or preview")
        book_id = str(body.get("book_id") or "")
        require(request, "book", book_id)
        options = body.get("options") or {}
        if not isinstance(options, dict) or not isinstance(body.get("chapters") or [], list):
            raise ApiError("chapters must be a list and options an object")
        # the book's saved split and reading aids, whatever the request says: the preflight, the estimate and the
        # render agree (an online reader drops the aids, preflight.LOCAL_OPTIONS)
        saved = book_settings.load(state.data_dir, book_id)
        options = {**options, "depth": saved.depth, **({"stress": saved.stress} if saved.stress else {})}
        person = person_of(request)
        if person.id != OWNER_ID:  # the owner's render controls are the owner's alone
            options = {k: v for k, v in options.items() if k not in preflight.OWNER_OPTIONS}
        else:
            try:
                owner_options(options)
            except ValueError as e:
                raise ApiError(str(e)) from None
            if "max_chars" in options and not is_cloud(str(body.get("engine") or "")) \
                    and options["max_chars"] > LOCAL_MAX_CHARS:
                raise ApiError(f"max_chars must be a whole number from {MAX_CHARS.start} to {LOCAL_MAX_CHARS} for a "
                               "reader on this computer")
            # the book's saved checks, whatever the request says, as its split (Try again keeps the job's own)
            options = {**options, **{k: v for k, v in (("takes", saved.takes), ("qa_level", saved.qa_level))
                                     if v is not None}}
        if person.id != OWNER_ID and "preview_chars" in options:  # a guest's preview is the studio's at most
            try:
                options = {**options, "preview_chars": min(int(options["preview_chars"]), media.PREVIEW_CHARS)}
            except (TypeError, ValueError):
                raise ApiError("preview_chars must be a number") from None
        try:
            chapters = [int(n) for n in body.get("chapters") or []]
        except (TypeError, ValueError):
            raise ApiError("chapters must be chapter numbers") from None
        # one voice or the cast: as asked (Try again checks the job as it was made), else as saved for the book
        voices = body.get("voices")
        if voices not in book_settings.VOICES:
            voices = book_settings.load(state.data_dir, book_id).voices
        return preflight.Plan(person=person, book_id=book_id, chapters=chapters,
                              engine=str(body.get("engine") or ""), voice=str(body.get("voice") or ""), kind=kind,
                              options=options, confirm_cost=body.get("confirm_cost") is True, voices=voices)

    async def checked(plan: preflight.Plan) -> tuple[list[preflight.Problem], preflight.Estimate]:
        def run():
            state.book(plan.book_id)  # 404 for a book that is gone
            return preflight.check(plan, preflight.studio_env(state))

        return await asyncio.to_thread(run)

    async def run_preflight(request: Request):
        problems, estimate = await checked(plan_of(request, await request.json()))
        return JSONResponse({"problems": [asdict(p) for p in problems], "estimate": asdict(estimate)})

    # ---- jobs: through the queue, paid for from the allowance -----------------------------------------------------
    def unprocessable(problems: list[preflight.Problem]) -> JSONResponse:
        return JSONResponse({"problems": [asdict(p) for p in problems]}, status_code=422)

    async def submit_job(request: Request):
        return await submit(request, plan_of(request, await request.json()))

    async def submit(request: Request, plan: preflight.Plan) -> JSONResponse:
        """A plan checked, its cost held from the allowance and queued: a new job, or one tried again."""
        problems, estimate = await checked(plan)
        if any(p.blocking for p in problems):
            return unprocessable(problems)
        options = preflight.applicable_options(plan.engine, plan.options, plan.voices)
        options["tts"] = plan.engine
        if not engine_caps(plan.engine).local:
            options["tts_voice"] = plan.voice  # an online engine's voice is the provider's, not a catalog voice
        info = state.core.library_read().get(plan.book_id)
        label = str(info.get("title") or "") if isinstance(info, dict) else ""
        asked = {"chapters": plan.chapters, "engine": plan.engine, "voice": plan.voice,
                 "options": {k: v for k, v in options.items() if k not in ADDED_OPTIONS}, "voices": plan.voices}
        with submitting:  # the check and the queuing as one step: two tabs' Make can't both pass the check
            same = live_twin(plan.person.id, plan.kind, plan.book_id, asked)
            if same is not None:  # Make again while it waits or runs: the one in line, not a second (review M17)
                return JSONResponse(job_item(same, for_guest(request)), status_code=200)
            rid, usd = None, estimate.usd or 0.0
            if usd > 0:
                try:
                    rid = state.ledger.reserve(plan.person, usd, label or plan.book_id)
                except OverAllowance as e:  # another tab's job took the money since the preflight
                    return unprocessable([preflight.over_allowance(usd, e.left)])
            payload = {"engine": plan.engine, "voice": plan.voice, "chapters": plan.chapters, "options": options,
                       "confirm_cost": plan.confirm_cost, "rid": rid, "usd": usd}
            entry = enqueue(plan.person.id, plan.kind, label or plan.book_id, plan.book_id, payload)
        return JSONResponse(job_item(entry, for_guest(request)), status_code=202)

    submitting = threading.Lock()

    def live_twin(pid: str, kind: str, book_id: str, asked: dict) -> Entry | None:
        """This person's entry of the same kind and book, waiting or running, asked with the same plan: the same
        reader, voice, chapters and options (the page's samePlan, on the server)."""
        def same(p: dict | None) -> bool:
            return p is not None and sorted(p["chapters"]) == sorted(asked["chapters"]) \
                and (p["engine"], p["voice"], p["options"], p["voices"]) \
                == (asked["engine"], asked["voice"], asked["options"], asked["voices"])

        return next((e for e in state.queue.entries(pid) if e.kind == kind and e.book_id == book_id
                     and e.state in ("waiting", "running") and not e.payload.get("remake_of") and same(plan_asked(e))),
                    None)

    def enqueue(pid: str, kind: str, label: str, book_id: str, payload: dict) -> Entry:
        """Queue an entry whose owner record is written before it can start; one that cannot be queued gives its
        reservation (payload["rid"]) back."""
        eid = new_id()
        try:
            state.owners.set("job", eid, pid)
            return state.queue.submit(pid, kind, label, book_id, payload, entry_id=eid)
        except BaseException:
            state.owners.drop("job", eid)
            if payload.get("rid"):
                state.ledger.release(payload["rid"])
            raise

    def start_render(entry: Entry) -> Job:
        """A queued render or preview, started as the classic page starts one. A guest whose books are not delivered
        renders under <output>/guests/<person>/, beside nothing the delivery service scans, and writes no outbox; one
        whose books are delivered renders "<book> (<name>)", so neither the m4b nor the outbox folder is anyone else's.
        Every guest's journal is under <work>/guests/<person>/: two people's books of one file name never share
        takes or chapters."""
        person = state.people.get(entry.pid)
        if person is None or person.revoked:
            raise ValueError("This person can no longer render")
        p = entry.payload
        if (refused := preflight.licence_gate(person, p["engine"])) is not None:  # whatever queued it
            raise ValueError(refused.message)
        options = dict(p["options"])
        if person.role != "owner" and engine_caps(p["engine"]).paid:  # never past what the allowance has left
            # what the reservation holds, less what earlier runs of a resumed render spent from it
            allowed = (state.ledger.left(person) or 0.0) + (p["usd"] if p["rid"] else 0.0) - entry.spent_usd
            asked = preflight.spending_cap(options)
            options["max_cost"] = allowed if asked is None else min(asked, allowed)
        delivered = person.role == "owner" or person.deliver_abs
        if not delivered:
            options["output_dir"] = str(config.output_dir() / "guests" / person.id)
        local = engine_caps(p["engine"]).local
        body = {"book_id": entry.book_id, "chapters": p["chapters"], "voice": p["voice"] if local else "",
                "options": options, "acknowledged": p["confirm_cost"],
                # a voice kept in the provider account is read as kept for the owner, and for a guest once shared
                "kept_voices": person.role == "owner" or saved_voice_shared(p["engine"], p["voice"], state.owners)}
        book_entry = state.book(entry.book_id)
        opts = state.core.build_options(body, book_entry, entry.kind)
        if preflight.voices_of(p) == "cast":  # the cast as this render can read it now, or no render at all
            opts.markup = preflight.cast_markup(state, person, entry.book_id, p,
                                                preflight.cast_copy(state.data_dir, entry.book_id, entry.id))
            if opts.markup is None:  # removed or spoiled since the click (re-check n3)
                raise ValueError(preflight.CAST_UNREADABLE)
        opts.outbox = delivered
        if person.role != "owner":
            if delivered:
                out = opts.output
                stem, suffix = (out.name, "") if opts.mp3 else (out.stem, out.suffix)  # mp3: a folder
                opts.output = out.with_name(f"{stem} ({safe_name(person.name) or person.id}){suffix}")
            if opts.work_dir is None:  # a preview has a fresh one of its own
                work = os.environ.get("FOLIVOX_WORK_DIR")
                root = Path(work).expanduser() if work else config.output_dir()
                opts.work_dir = root / "guests" / person.id / f"{opts.output.stem}.folivox"
        if p.get("remake_of"):  # a re-make writes beside its book; fold makes it the download once it is whole
            opts.work_dir = opts.resolved_work_dir()
            opts.outbox_stem = opts.output.stem
            opts.output = Path(opts.work_dir) / "remake" / opts.output.name
            opts.whole = True
            root = os.environ.get(outbox_env, "").strip()
            if opts.outbox and root:  # its chapters are delivered only once it is the book (re-review R6)
                opts.outbox_staging = Path(opts.work_dir) / "remake" / "outbox"
                state.queue.update_payload(entry, outbox={"staged": str(opts.outbox_staging / opts.outbox_stem),
                                                          "folder": str(Path(root).expanduser() / opts.outbox_stem)})
        opts.output.parent.mkdir(parents=True, exist_ok=True)
        jid = new_job_id()
        state.owners.set("job", jid, entry.pid)  # before it runs: a job nobody owns never starts
        try:
            return state.manager.start(entry.kind, entry.book_id, book_entry["book"], opts, job_id=jid)
        except BaseException:
            state.owners.drop("job", jid)
            raise

    settled: set[str] = set()
    settle_lock = threading.Lock()

    def spent(entry: Entry, job: Job) -> float:
        """What a job that started cost: a render reports its spending; a voice made from a description is billed
        for the takes the provider made, all of them when it finished (whether or not one is kept)."""
        with job.cond:
            if entry.kind != "voice":
                return next((e["usd"] for e in reversed(job.events)
                             if e["type"] == "spend" and e.get("usd") is not None), 0.0)
            made = sum(1 for e in job.events if e["type"] == "take")
        usd = entry.payload.get("usd") or 0.0
        if entry.state == "done":
            return usd
        total = job.params["takes"] * len(job.params["texts"])
        return usd * min(made, total) / total

    def settle(entry: Entry, job: Job | None) -> None:
        """An entry has ended: its reservation becomes what its runs spent (the queue adds up each run's last
        spend, a render resumed after a restart having several), or goes back whole when no run ever started. A job
        that reserved nothing (the owner, on an engine with no known price) still has its spending recorded."""
        with settle_lock:
            if entry.id in settled:
                return
            settled.add(entry.id)
        rid = entry.payload.get("rid")
        usd = entry.spent_usd
        if job is None and not usd:
            if rid:
                state.ledger.release(rid)
            return
        if rid:
            state.ledger.settle(rid, usd)
        elif usd > 0 and (person := state.people.get(entry.pid)) is not None:
            state.ledger.settle(state.ledger.reserve(person, 0.0, entry.label), usd)

    def output_record(job: Job | None) -> dict | None:
        """What a finished job wrote (see :func:`outputs.record`); None when it wrote nothing that is there. A result is
        set only by a render that finished, and the done hooks run just before the job's state says so."""
        if job is None or not job.result or not Path(job.result).exists():
            return None
        return outputs.record(Path(job.result), seconds=None, chapters=None, now=time.time())

    missing_cache: dict[str, tuple[float, bool]] = {}  # entry id -> (when asked, the answer)

    def output_missing(entry: Entry) -> bool:
        """A done render whose audio is gone (or was never recorded); asked once per entry per MISSING_TTL, as the
        check reads the disk."""
        if entry.kind != "render" or entry.state != "done":
            return False
        now = time.monotonic()
        cached = missing_cache.get(entry.id)
        if cached is not None and now - cached[0] < MISSING_TTL:
            return cached[1]
        rec = entry.payload.get("output") or output_record(state.manager.jobs.get(entry.job_id or ""))
        if rec is None:
            return True  # nothing recorded yet: not remembered, the record may be on its way
        gone = outputs.locate(rec, outputs.moved_dirs()) is None
        missing_cache[entry.id] = (now, gone)
        return gone

    def keep_output(entry: Entry, job: Job | None) -> None:
        """A finished render's output, recorded on its entry as it ends, so the entry downloads its own audio and finds
        it again when something moved it (as the book's audio is found)."""
        if entry.state == "done" and entry.kind in ("render", "preview"):
            rec = output_record(job)
            if rec is not None:
                state.queue.update_payload(entry, output=rec)

    def keep_timings(entry: Entry, job: Job | None) -> None:
        """Where an ended render's time went, kept on its entry: the job is gone after a restart."""
        breakdown = job.breakdown() if job is not None else None
        if breakdown is not None:
            state.queue.update_payload(entry, timings=breakdown)

    def engine_options(entry: Entry) -> RenderOptions:
        """What a waiting render's engine is, without reading its book: enough to know its native server."""
        p = entry.payload
        return RenderOptions(output=Path("next.m4b"), tts=p["engine"],
                             tts_build=str((p.get("options") or {}).get("tts_build") or "auto"))

    state.queue.register("render", start_render)
    state.queue.register("preview", start_render)
    state.queue.peeks["render"] = state.queue.peeks["preview"] = engine_options
    state.queue.spend_of = spent
    state.queue.ended.append(settle)
    state.queue.ended.append(keep_output)
    state.queue.ended.append(keep_timings)

    def keep_work(entry: Entry, job: Job | None) -> None:
        """A render's work folder, recorded on its entry as it ends: its journal holds the takes and the phoneme
        check's flags (Words to check lists them), and a restart forgets the job but keeps the entry."""
        if entry.kind == "render" and job is not None and job.opts is not None:
            state.queue.update_payload(entry, work_dir=str(job.opts.resolved_work_dir()))

    state.queue.ended.append(keep_work)

    def forget(entry: Entry) -> bool:
        """An ended entry leaves the queue (and queue.json); its files stay, but for the copy of the cast it read (a
        guest's character names, re-check n2). False when it is still live."""
        if not state.queue.remove(entry.id):
            return False
        state.owners.drop("job", entry.id)
        preflight.cast_copy(state.data_dir, entry.book_id, entry.id).unlink(missing_ok=True)  # the cast it read
        missing_cache.pop(entry.id, None)
        return True

    def forget_revoked(entry: Entry, job: Job | None) -> None:
        """A revoked guest's entry that was live when their access ended is forgotten as it ends."""
        person = state.people.get(entry.pid)
        if person is not None and person.revoked:
            forget(entry)

    state.queue.ended.append(forget_revoked)

    def plan_asked(entry: Entry) -> dict | None:
        """A render's or preview's plan as it was asked (a page checks it before it tries again), without the render
        settings the studio added to it; None for another kind."""
        p = entry.payload
        if entry.kind not in ("render", "preview") or "engine" not in p:
            return None
        options = {k: v for k, v in (p.get("options") or {}).items() if k not in ADDED_OPTIONS}
        return {"chapters": p["chapters"], "engine": p["engine"], "voice": p["voice"], "options": options,
                "voices": preflight.voices_of(p)}

    def job_item(entry: Entry, for_guest: bool) -> dict:
        """A queue entry with its job; for a guest, with no paths and its errors in plain words."""
        job = state.manager.jobs.get(entry.job_id) if entry.job_id else None
        position = state.queue.position(entry.id)
        summary = job.summary() if job else None
        item = {**entry.public(), "person": named(entry.pid), "job": summary, "position": position,
                "status": status(position), "kept": entry.payload.get("kept"),  # kept: the voice a design became
                "mp3": bool((entry.payload.get("options") or {}).get("mp3")),  # its download is a zip of mp3s
                "plan": plan_asked(entry), "missing": output_missing(entry),
                "listen": listen.count(state, entry),  # places to listen to (Wave 2)
                "remake_of": entry.payload.get("remake_of"), "remake": entry.payload.get("remake"),
                # Wave 2: its reader was made ready ahead ("Starting soon"), or every part is made and only the
                # chapters' putting together is left ("Putting the chapters together…"); never stage timings
                "prestarted": entry.state == "waiting" and state.queue.prestarted == entry.id,
                # a re-make counts the parts it reuses as done from its start: never "putting together" from there
                "finishing_remake": entry.id in finishing_remakes,  # a restart finishing its re-make (T5)
                "finishing": entry.state == "running" and summary is not None and not entry.payload.get("remake_of")
                and summary["total_chars"] > 0 and summary["done_chars"] >= summary["total_chars"],
                # the last re-make or part made again that failed or was stopped, until one ends well (review I7)
                "last_remake": entry.payload.get("last_remake"),
                # why it failed, as a code the page words for everyone; the owner also reads the raw error (I5)
                "cause": plain.cause(entry.error, entry.state) if entry.state in ("error", "cancelled") else None}
        if for_guest:
            item["error"] = None  # the cause is the guest's; the page words it (one source for the words)
            item["job"] = plain.job(summary) if summary else None
        else:  # where the time went (folivox.timing): the owner's diagnostics
            item["timings"] = entry.payload.get("timings") or (summary or {}).get("timings")
        return item

    state.job_item = job_item

    def requeue(entry: Entry, extra: dict, usd: float = 0.0, paid: bool | None = None) -> Entry:
        """An ended render's plan queued again, as it was asked, tied to it by ``extra`` (``remake_of``, ``remake``):
        Make this part again and the automatic re-make (Wave 2). Its journal makes only the parts whose takes are not
        kept. ``usd``: a paid re-make's price, held from the allowance (OverAllowance when it is not there); ``paid``:
        the person agreed to pay (a paid reader whose price is not known has no ``usd``). The finished book's plan is
        kept in its journal, so a re-make that stops puts it back (fold). The licence gate runs first
        (preflight.LicenceRefused), then for a cast job its cast checks (preflight.CastRefused, review m3): nothing is
        held or queued for a reader the person may not use now, nor for a cast that can't read it now."""
        p = entry.payload
        preflight.require_licence(state.people.get(entry.pid), p["engine"])
        preflight.require_cast(state, state.people.get(entry.pid), entry.book_id, p)  # a cast job: its cast now
        rid = None
        if usd > 0:
            person = state.people.get(entry.pid)
            if person is None:
                raise ValueError("This person can no longer render")
            rid = state.ledger.reserve(person, usd, entry.label)
        snap = secrets.token_hex(6)
        j = listen.journal_of(p.get("work_dir"))
        if j is not None:
            try:
                j.set_meta(**{f"plan_before_{snap}": j.plan_rows()})
            finally:
                j.close()
        payload = {"engine": p["engine"], "voice": p["voice"], "chapters": list(p["chapters"]),
                   "options": dict(p["options"]), "confirm_cost": usd > 0 if paid is None else paid, "rid": rid,
                   "usd": usd, "plan_before": snap if j is not None else None, **extra}
        return enqueue(entry.pid, "render", entry.label, entry.book_id, payload)

    state.requeue = requeue

    # ---- the re-make machinery (one change of a journal at a time, folding, deliveries): ui/remake_fold.py (I8) ----
    remakes = RemakeFold(state, forget, missing_cache)
    finishing_remakes = remakes.finishing_remakes
    remakes.start()

    async def job_items(entries: list[Entry], for_guest: bool) -> list[dict]:
        """:func:`job_item` of each entry, off the event loop: a done render's file check reads the disk."""
        return await asyncio.to_thread(lambda: [job_item(e, for_guest) for e in entries])

    def entry_of(request: Request) -> Entry:
        eid = request.path_params["entry_id"]
        require(request, "job", eid)
        entry = state.queue.get(eid)
        if entry is None:
            raise ApiError("Not found", 404)
        return entry

    async def list_jobs(request: Request):
        person = person_of(request)
        entries = state.queue.entries(None if person.id == OWNER_ID else person.id)
        return JSONResponse({"jobs": await job_items(entries, for_guest(request))})

    async def get_job(request: Request):
        return JSONResponse((await job_items([entry_of(request)], for_guest(request)))[0])

    async def cancel_job(request: Request):
        entry = entry_of(request)
        state.queue.cancel(entry.id)
        return JSONResponse((await job_items([entry], for_guest(request)))[0])

    def rendered(request: Request) -> Entry:
        """A render's or preview's entry of the person asking (or of anyone, for the owner)."""
        entry = entry_of(request)
        if entry.kind not in ("render", "preview"):
            raise ApiError("Not found", 404)
        return entry

    async def again_job(request: Request):
        """An ended render or preview, tried again: its plan goes through the checks, the allowance and the queue as a
        new job does. Consent to spend is per action: a paid one needs {"confirm_cost": true} in this request, never
        the first job's."""
        entry = rendered(request)
        if entry.state in ("waiting", "running"):
            raise ApiError(STOP_FIRST, 409)
        try:
            body = await request.json()
        except ValueError:  # no body: nothing agreed to
            body = None
        p = entry.payload
        # the job as it was made, its own split and chapters with it: only a new Make takes the book's saved split
        plan = preflight.Plan(person=person_of(request), book_id=entry.book_id, chapters=list(p["chapters"]),
                              engine=p["engine"], voice=p["voice"], kind=entry.kind, options=dict(p["options"]),
                              confirm_cost=isinstance(body, dict) and body.get("confirm_cost") is True,
                              voices=preflight.voices_of(p))
        require(request, "book", plan.book_id)
        return await submit(request, plan)

    async def download_job(request: Request):
        """The entry's own output, as its render wrote it: the m4b, or a zip of the mp3s (not the book's newest)."""
        entry = rendered(request)
        if entry.state != "done":
            raise ApiError(NOT_READY, 409)
        # recorded as the entry ended; a request in that same moment reads the job itself
        rec = entry.payload.get("output") or output_record(state.manager.jobs.get(entry.job_id or ""))
        found = await asyncio.to_thread(outputs.locate, rec, outputs.moved_dirs()) if rec else None
        if found is None:
            raise ApiError("Not found", 404)
        return media.audio_download(rec, found)

    async def remove_job(request: Request):
        """An ended entry (done, failed or stopped) leaves its person's list; a live one is stopped first."""
        if not forget(entry_of(request)):
            raise ApiError(STOP_FIRST, 409)
        return JSONResponse({"ok": True})

    async def job_events(request: Request):
        """The job's events as the classic stream sends them; a guest's are seen through :func:`plain.event` (the
        ids stay the classic ones, so a reconnect resumes where it left off). The owner's ``?log=1`` sends only what
        the Log shows (:func:`is_log`): a long book's fragments and progress stay off the wire."""
        guest = for_guest(request)
        log = not guest and request.query_params.get("log") == "1"

        def view(ev: dict) -> dict | None:
            if guest:
                return plain.event(ev)
            return ev if not log or is_log(ev) else None

        entry = entry_of(request)
        if entry.job_id is None:
            raise ApiError(NOT_STARTED, 409)
        job = state.manager.jobs.get(entry.job_id)
        if job is None:
            raise ApiError("Not found", 404)
        try:
            idx = int(request.headers.get("last-event-id", -1)) + 1
        except ValueError:
            idx = 0

        async def stream():
            nonlocal idx
            while True:
                new, finished = await asyncio.to_thread(job.wait_events, idx)
                for ev in new:
                    shown = view(ev)
                    if shown is not None:
                        yield f"id: {idx}\ndata: {json.dumps(shown)}\n\n"
                    idx += 1
                if finished:
                    return
                if not new:
                    yield ": keep-alive\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---- voices: the built-in ones for everyone, a person's own for them alone ---------------------------------
    def to_job(name: str, kinds: tuple[str, ...] | None = None):
        """A classic job route, for the job a queued entry became (``kinds``: the entry kinds it is for)."""
        async def handler(request: Request):
            entry = entry_of(request)
            if kinds is not None and entry.kind not in kinds:
                raise ApiError("Not found", 404)
            if entry.job_id is None:
                raise ApiError(NOT_STARTED, 409)
            request.scope["path_params"] = {**request.path_params, "job_id": entry.job_id}
            return await state.core.handlers[name](request)
        return handler

    return SimpleNamespace(routes=[
        Route("/api/v2/preflight", run_preflight, methods=["POST"]),
        Route("/api/v2/jobs", list_jobs),
        Route("/api/v2/jobs", submit_job, methods=["POST"]),
        Route("/api/v2/jobs/{entry_id}", get_job),
        Route("/api/v2/jobs/{entry_id}", remove_job, methods=["DELETE"]),
        Route("/api/v2/jobs/{entry_id}/events", job_events),
        Route("/api/v2/jobs/{entry_id}/cancel", cancel_job, methods=["POST"]),
        Route("/api/v2/jobs/{entry_id}/again", again_job, methods=["POST"]),
        Route("/api/v2/jobs/{entry_id}/download", download_job),
        Route("/api/v2/jobs/{entry_id}/chapters/{n:int}", to_job("job_chapter", ("render", "preview"))),
    ], submit=submit, forget=forget, forget_revoked=forget_revoked, job_items=job_items, job_item=job_item,
        unprocessable=unprocessable, enqueue=enqueue, entry_of=entry_of)
