"""The people-aware API: /api/v2/..., each route checks who owns the book or job, then calls the classic handler."""
from __future__ import annotations

import asyncio
import os
import re
import threading
from dataclasses import asdict
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox import config
from folivox.audio.assemble import safe_name
from folivox.ui import preflight
from folivox.ui.allowance import OverAllowance
from folivox.ui.capabilities import engine_caps
from folivox.ui.jobs import Job
from folivox.ui.ownership import require, visible
from folivox.ui.people import OWNER_ID
from folivox.ui.queue import Entry, status
from folivox.ui.sessions import person_of

BOOK_HANDLERS = (("/meta", "GET", "get_meta"), ("/meta", "PUT", "put_meta"),
                 ("/pronounce", "GET", "get_pronounce"), ("/pronounce", "PUT", "put_pronounce"),
                 ("/cover", "GET", "get_cover"), ("/audio", "GET", "book_audio"),
                 ("/chapters", "GET", "book_chapters"))


def routes(ApiError, state) -> list[Route]:
    def salt_of(request: Request) -> str:
        pid = person_of(request).id
        return "" if pid == OWNER_ID else pid  # the owner's books keep the ids they always had

    def named(pid: str) -> dict:
        p = state.people.get(pid)
        return {"id": pid, "name": p.name if p else pid}

    def listed(book_id: str, info: dict) -> dict:
        return {"book_id": book_id, **{k: v for k, v in info.items() if k != "output"},
                "person": named(state.owners.owner_of("book", book_id))}

    async def me(request: Request):
        p = person_of(request)
        return JSONResponse({"id": p.id, "name": p.name, "role": p.role})

    async def list_books(request: Request):
        lib = state.core.library_read()
        books = [listed(bid, info) for bid, info in lib.items()
                 if isinstance(info, dict) and visible(request, "book", bid)]
        books.sort(key=lambda b: b.get("used", 0), reverse=True)
        return JSONResponse({"books": books})

    def own(request: Request, summary: dict) -> JSONResponse:
        state.owners.set("book", summary["book_id"], person_of(request).id)
        return JSONResponse({**summary, "person": named(person_of(request).id)})

    async def upload_book(request: Request):
        from folivox.ui.app import MAX_UPLOAD

        form = await request.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            raise ApiError("No file in the request")
        data = await f.read()
        if len(data) > MAX_UPLOAD:
            raise ApiError("File is too large", 413)
        summary = await asyncio.to_thread(state.core.store_book, data, f.filename or "", salt_of(request))
        return own(request, summary)

    async def paste_text(request: Request):
        from folivox.ui.app import MAX_UPLOAD

        body = await request.json()
        if not isinstance(body, dict):
            raise ApiError("The text is empty")
        text = str(body.get("text") or "").strip()
        if not text:
            raise ApiError("The text is empty")
        if len(text.encode("utf-8")) > MAX_UPLOAD:
            raise ApiError("Text is too large", 413)
        title = " ".join(str(body.get("title") or "").split())
        if not title:
            title = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")[:60].rstrip()
        title = re.sub(r'[\\/:*?"<>|]', " ", title).replace(" - ", " – ").strip(" .") or "Pasted text"
        summary = await asyncio.to_thread(state.core.store_text, title, text, salt_of(request))
        return own(request, summary)

    async def get_book(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        info = state.core.library_read().get(bid)
        if not isinstance(info, dict):
            raise ApiError("Unknown book", 404)
        return JSONResponse(listed(bid, info))

    async def remove_book(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        out = await state.core.handlers["remove_book"](request)
        state.owners.drop("book", bid)
        return out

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
        try:
            chapters = [int(n) for n in body.get("chapters") or []]
        except (TypeError, ValueError):
            raise ApiError("chapters must be chapter numbers") from None
        return preflight.Plan(person=person_of(request), book_id=book_id, chapters=chapters,
                              engine=str(body.get("engine") or ""), voice=str(body.get("voice") or ""), kind=kind,
                              options=options, confirm_cost=body.get("confirm_cost") is True)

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
        plan = plan_of(request, await request.json())
        problems, estimate = await checked(plan)
        if any(p.blocking for p in problems):
            return unprocessable(problems)
        options = preflight.applicable_options(plan.engine, plan.options)
        options["tts"] = plan.engine
        if not engine_caps(plan.engine).local:
            options["tts_voice"] = plan.voice  # an online engine's voice is the provider's, not a catalog voice
        info = state.core.library_read().get(plan.book_id)
        label = str(info.get("title") or "") if isinstance(info, dict) else ""
        rid, usd = None, estimate.usd or 0.0
        if usd > 0:
            try:
                rid = state.ledger.reserve(plan.person, usd, label or plan.book_id)
            except OverAllowance as e:  # another tab's job took the money since the preflight
                return unprocessable([preflight.Problem(
                    "over_allowance", f"This would cost about ${usd:.2f}, and you have ${e.left:.2f} left.", True)])
        payload = {"engine": plan.engine, "voice": plan.voice, "chapters": plan.chapters, "options": options,
                   "confirm_cost": plan.confirm_cost, "rid": rid, "usd": usd}
        entry = state.queue.submit(plan.person.id, plan.kind, label or plan.book_id, plan.book_id, payload)
        state.owners.set("job", entry.id, plan.person.id)
        return JSONResponse(job_item(entry), status_code=202)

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
        options = dict(p["options"])
        if person.role != "owner" and engine_caps(p["engine"]).paid:  # never past what the allowance has left
            allowed = (state.ledger.left(person) or 0.0) + (p["usd"] if p["rid"] else 0.0)
            asked = preflight.spending_cap(options)
            options["max_cost"] = allowed if asked is None else min(asked, allowed)
        delivered = person.role == "owner" or person.deliver_abs
        if not delivered:
            options["output_dir"] = str(config.output_dir() / "guests" / person.id)
        local = engine_caps(p["engine"]).local
        body = {"book_id": entry.book_id, "chapters": p["chapters"], "voice": p["voice"] if local else "",
                "options": options, "acknowledged": p["confirm_cost"]}
        book_entry = state.book(entry.book_id)
        opts = state.core.build_options(body, book_entry, entry.kind)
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
        opts.output.parent.mkdir(parents=True, exist_ok=True)
        job = state.manager.start(entry.kind, entry.book_id, book_entry["book"], opts)
        state.owners.set("job", job.id, entry.pid)
        return job

    settled: set[str] = set()
    settle_lock = threading.Lock()

    def settle(entry: Entry, job: Job | None) -> None:
        """An entry has ended: its reservation becomes what the job last reported spending, or goes back whole when
        the job never started. A job that reserved nothing (the owner, on an engine with no known price) still has
        its spending recorded."""
        with settle_lock:
            if entry.id in settled:
                return
            settled.add(entry.id)
        rid = entry.payload.get("rid")
        if job is None:
            if rid:
                state.ledger.release(rid)
            return
        with job.cond:
            usd = next((e["usd"] for e in reversed(job.events) if e["type"] == "spend" and e.get("usd") is not None),
                       0.0)
        if rid:
            state.ledger.settle(rid, usd)
        elif usd > 0 and (person := state.people.get(entry.pid)) is not None:
            state.ledger.settle(state.ledger.reserve(person, 0.0, entry.label), usd)

    state.queue.register("render", start_render)
    state.queue.register("preview", start_render)
    state.queue.ended.append(settle)

    def job_item(entry: Entry) -> dict:
        job = state.manager.jobs.get(entry.job_id) if entry.job_id else None
        position = state.queue.position(entry.id)
        return {**entry.public(), "person": named(entry.pid), "job": job.summary() if job else None,
                "position": position, "status": status(position)}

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
        return JSONResponse({"jobs": [job_item(e) for e in entries]})

    async def get_job(request: Request):
        return JSONResponse(job_item(entry_of(request)))

    async def cancel_job(request: Request):
        entry = entry_of(request)
        state.queue.cancel(entry.id)
        return JSONResponse(job_item(entry))

    def to_job(name: str):
        """A classic job route, for the job a queued entry became."""
        async def handler(request: Request):
            entry = entry_of(request)
            if entry.job_id is None:
                raise ApiError("This job hasn't started yet", 409)
            request.scope["path_params"] = {**request.path_params, "job_id": entry.job_id}
            return await state.core.handlers[name](request)
        return handler

    def delegate(name: str):
        async def handler(request: Request):
            require(request, "book", request.path_params["book_id"])
            return await state.core.handlers[name](request)
        return handler

    out = [Route("/api/v2/me", me),
           Route("/api/v2/books", list_books),
           Route("/api/v2/books", upload_book, methods=["POST"]),
           Route("/api/v2/books/text", paste_text, methods=["POST"]),
           Route("/api/v2/books/{book_id}", get_book),
           Route("/api/v2/books/{book_id}", remove_book, methods=["DELETE"]),
           Route("/api/v2/preflight", run_preflight, methods=["POST"]),
           Route("/api/v2/jobs", list_jobs),
           Route("/api/v2/jobs", submit_job, methods=["POST"]),
           Route("/api/v2/jobs/{entry_id}", get_job),
           Route("/api/v2/jobs/{entry_id}/events", to_job("job_events")),
           Route("/api/v2/jobs/{entry_id}/cancel", cancel_job, methods=["POST"]),
           Route("/api/v2/jobs/{entry_id}/chapters/{n:int}", to_job("job_chapter"))]
    for suffix, method, name in BOOK_HANDLERS:
        out.append(Route(f"/api/v2/books/{{book_id}}{suffix}", delegate(name), methods=[method]))
    return out
