"""The people-aware API: /api/v2/..., each route checks who owns the book, job or voice, then calls the classic
handler."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import threading
import time
import unicodedata
from dataclasses import asdict
from math import isfinite
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from folivox import config, diag
from folivox import voices as catalog
from folivox.audio.assemble import safe_name
from folivox.lang.ru import TRANSLIT
from folivox.outbox import ENV as outbox_env
from folivox.outbox import deliver as deliver_staged
from folivox.pipeline import RenderOptions
from folivox.providers import ProviderError
from folivox.tts import ENGINES, builds, licences
from folivox.tts.consent import is_public
from folivox.ui import listen, media, outputs, plain, preflight, voice_checks, warm
from folivox.ui.allowance import OverAllowance
from folivox.ui.capabilities import (
    GUEST_REASONS,
    EngineCaps,
    engine_caps,
    terms_due,
    voice_kind,
    voice_reason,
    voice_shared,
    voice_visible,
)
from folivox.ui.jobs import Job, new_job_id
from folivox.ui.ownership import require, visible
from folivox.ui.people import DEFAULT_TEMPLATE, OWNER_ID, Person
from folivox.ui.queue import Entry, new_id, status
from folivox.ui.sessions import person_of
from folivox.voices import VoiceEntry

BOOK_HANDLERS = (("/meta", "GET", "get_meta"), ("/meta", "PUT", "put_meta"),
                 ("/pronounce", "GET", "get_pronounce"), ("/pronounce", "PUT", "put_pronounce"),
                 ("/cover", "GET", "get_cover"), ("/audio", "GET", "book_audio"),
                 ("/chapters", "GET", "book_chapters"))
CONSENT = "Please confirm this is your voice, or the voice of someone who agreed."
PUBLIC_IS_THE_OWNERS = "Only the studio's owner can add a public figure's voice."
NAME_TAKEN = "That name is taken"
OWNERS_ONLY = "Only the studio's owner can do this."
READER_ORDER_BAD = "order must list this studio's local readers, each once"
NOT_STARTED = "This job hasn't started yet"
STOP_FIRST = "Stop it first."
NOT_READY = "Not ready yet."
DELIVERY_RETRY_SECONDS = 600.0  # a re-make's chapters that could not be delivered are tried again this often
MISSING_TTL = 30.0  # seconds an entry's "its file is gone" answer is kept (read at call time)
ADDED_OPTIONS = ("tts", "tts_voice", "use_markup")  # what a job's stored options hold beyond what was asked
PERSON_FIELDS = (*DEFAULT_TEMPLATE, "name")  # what the owner may change on a guest
DESIGN_TAKES = 3  # candidates a description makes, as the classic page asks for
TERMS_UNAVAILABLE = "The terms can't be shown right now. Try again in a while."
TERMS_MISMATCH = "The terms can't be shown right now. Ask the studio's owner."
TERMS_NOT_YOURS = "None of your readers needs these terms."
TERMS_CHANGED = "These terms have changed. Read them again."
OWNER_ACCEPTS_CLASSIC = "The owner accepts licences in the classic studio."


def owner_only_grant(engine: str) -> str:
    from folivox.ui.capabilities import LABELS

    name = LABELS.get(engine, engine)
    return f"{name} can't be given to guests: its licence keeps it for the studio's owner."


def slug(name: str) -> str:
    s = unicodedata.normalize("NFD", "".join(TRANSLIT.get(c, c) for c in name.lower()))
    return re.sub(r"[^a-z0-9]+", "-", re.sub("[\u0300-\u036f]", "", s)).strip("-")[:40]


def voice_id(pid: str, name: str) -> str:
    """A person's voice is "<person>-<name>"; the owner's is the name alone, as upstream names it. A name with no
    latin letters or digits gets a short hash of itself."""
    base = slug(name) or hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    return base if pid == OWNER_ID else f"{pid}-{base}"[:41].rstrip("-")


def routes(ApiError, state) -> list[Route]:
    def for_guest(request: Request) -> bool:
        """The person asking reads a guest's words (see :mod:`folivox.ui.plain`), not the studio's own."""
        return person_of(request).id != OWNER_ID

    def salt_of(request: Request) -> str:
        pid = person_of(request).id
        return "" if pid == OWNER_ID else pid  # the owner's books keep the ids they always had

    def named(pid: str) -> dict:
        p = state.people.get(pid)
        return {"id": pid, "name": p.name if p else pid}

    def listed(book_id: str, info: dict) -> dict:
        return {"book_id": book_id, **{k: v for k, v in info.items() if k != "output"},
                "person": named(state.owners.owner_of("book", book_id))}

    def design_keyed() -> bool:
        """A provider that makes voices from a description has a key here."""
        from folivox.voicegen.cloud import cloud_providers

        for cls in cloud_providers().values():
            if "design" in cls.modes:
                ks = media.key_state(cls)
                if ks["key_in_env"] or ks["key_saved"]:
                    return True
        return False

    def reader_states(p: Person, env: preflight.Env) -> list[tuple[EngineCaps, str | None]]:
        """The person's readers, each with why it can't run now (None: it can), the one loop /me and the reader pick
        share (review M16). A paid reader with nothing left of the allowance doesn't run, in both."""
        left = state.ledger.left(p)
        spent = left is not None and left <= 0
        out = []
        for name in ENGINES.names():
            if p.id != OWNER_ID and name not in p.engines:
                continue
            try:
                caps = engine_caps(name)
            except ProviderError:  # a guest's engine that is no longer installed
                continue
            try:
                why = preflight.readiness(p, caps, env)
            except Exception:  # noqa: BLE001 — one reader's check failing must not fail the others
                diag.event("reader check failed", level=40, exc_info=True, engine=name)
                why = preflight.READINESS_UNKNOWN
            if why is None and caps.paid and spent:
                why = preflight.ALLOWANCE_SPENT
            out.append((caps, why))
        return out

    def readers(p: Person) -> list[dict]:
        """The person's readers, each saying whether it can run now and, when not, why (as the preflight says it)."""
        out = []
        for caps, why in reader_states(p, preflight.studio_env(state)):
            fields = asdict(caps)
            lic = builds.guest_terms(caps.name)
            terms = (None if p.id == OWNER_ID or lic is None
                     else {"id": lic.id, "accepted": terms_due(p, caps.name) is None})
            out.append({**fields, "voice_kinds": sorted(fields["voice_kinds"]), "ready": why is None, "why": why,
                        "guests": builds.guest_class(caps.name), "terms": terms})
        return out

    async def me(request: Request):
        p = person_of(request)
        left = state.ledger.left(p)
        engines = await asyncio.to_thread(readers, p)
        return JSONResponse({"id": p.id, "name": p.name, "role": p.role, "engines": engines,
                             "default_engine": p.default_engine, "default_voice": p.default_voice,
                             "may_design": p.may_design, "deliver_abs": p.deliver_abs,
                             # Describe is offered: turned on, something left to pay with, and a provider to ask
                             "transcriber": state.transcriber(),
                             "can_describe": p.may_design and (left is None or left > 0) and design_keyed(),
                             "allowance": {"usd": p.allowance_usd, "period": p.allowance_period, "left": left}})

    # ---- the owner's: people, their template, the queue ----------------------------------------------------------
    def owners(fn):
        async def handler(request: Request):
            if person_of(request).id != OWNER_ID:
                raise ApiError(OWNERS_ONLY, 403)
            return await fn(request)
        return handler

    def person_row(p: Person) -> dict:
        return {**asdict(p), "spent": state.ledger.spent(p), "left": state.ledger.left(p)}

    def link_to(request: Request, code: str) -> str:
        https = request.url.scheme == "https" or (state.network and request.headers.get("x-forwarded-proto") == "https")
        return f"{'https' if https else 'http'}://{request.url.netloc}/join/{code}"

    async def json_object(request: Request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise ApiError("The request body must be a JSON object")
        return body

    def settings(body: dict, allowed: tuple[str, ...], current: dict, template: bool = False) -> dict:
        """The fields of a person or the template that a body changes, checked; nothing is changed here. A guest keeps
        an owner-only reader given before the guard; the template never does (every invite would copy it)."""
        bad = sorted(set(body) - set(allowed))
        if bad:
            raise ApiError(f"Can't change: {', '.join(bad)}")
        known = ENGINES.names()
        out = {}
        for k, v in body.items():
            if k == "engines":
                if not isinstance(v, list) or not all(isinstance(n, str) and n in known for n in v) or not v:
                    raise ApiError("engines must be a list of engine names this studio has")
                v = list(dict.fromkeys(v))
                held = set() if template else set(current.get("engines") or ())  # a grant from before the guard stays
                barred = [n for n in v if n not in held and builds.guest_class(n) == builds.OWNER_ONLY]
                if barred:
                    raise ApiError(owner_only_grant(barred[0]))
            elif k == "default_engine":
                continue  # derived from the reader order (review I3); an older page still sends it
            elif k in ("name", "default_voice"):
                if not isinstance(v, str) or (k == "name" and not v.strip()):
                    raise ApiError(f"{k} must be text" + (", and not empty" if k == "name" else ""))
                v = " ".join(v.split())[:60] if k == "name" else v
            elif k in ("may_design", "deliver_abs"):
                if not isinstance(v, bool):
                    raise ApiError(f"{k} must be true or false")
            elif k == "allowance_usd":
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) or v < 0:
                    raise ApiError("allowance_usd must be a number, zero or more")
                v = float(v)
            elif k == "allowance_period" and v not in ("once", "month"):
                raise ApiError("allowance_period must be once or month")
            out[k] = v
        return out

    async def list_people(request: Request):
        return JSONResponse([person_row(p) for p in state.people.list()])

    async def invite(request: Request):
        name = " ".join(str((await json_object(request)).get("name") or "").split())[:60]
        if not name:
            raise ApiError("Give the person a name")
        person, code = state.people.invite(name)
        return JSONResponse({"person": person_row(person), "link": link_to(request, code)})

    def guest_of(request: Request) -> Person:
        pid = request.path_params["person_id"]
        if pid == OWNER_ID:
            raise ApiError("The owner can't be changed here")
        person = state.people.get(pid)
        if person is None:
            raise ApiError("Not found", 404)
        return person

    async def reissue(request: Request):
        person = guest_of(request)
        return JSONResponse({"link": link_to(request, state.people.reissue(person.id))})

    def start_engines() -> dict[str, str]:
        """Each guest's start reader now, and the template's (under ""), to compare after a change."""
        return {"": state.people.template()["default_engine"],
                **{p.id: p.default_engine for p in state.people.list() if p.role != "owner"}}

    def recheck_start_voices(before: dict[str, str]) -> None:
        """A start reader that moved (the reader order, or a guest's readers) keeps the start voice only when the new
        reader can use it; else the voice goes, and the studio picks one as it does for a new guest (batch 1 re-check:
        Gwen's bundled voice stayed when the order moved her to Fish S2, which can't read it)."""
        env = preflight.studio_env(state)

        def fits(voice: str, engine: str) -> bool:
            try:
                if not engine_caps(engine).local:
                    return True  # an online reader reads with its own voices
                entry = env.voice(state.people.owner(), voice)
                return entry is not None and env.voice_reason(entry, engine) is None
            except Exception:  # noqa: BLE001 — a reader that can't say keeps nothing it may not read
                return False

        t = state.people.template()
        moved = before.get("") != t["default_engine"]
        if t["default_voice"] and moved and not fits(t["default_voice"], t["default_engine"]):
            state.people.set_template(default_voice="")
        for p in state.people.list():
            if p.role == "owner" or not p.default_voice or before.get(p.id) in (None, p.default_engine):
                continue
            if not fits(p.default_voice, p.default_engine):
                state.people.update(p.id, default_voice="")

    async def change_person(request: Request):
        person = guest_of(request)
        changes = settings(await json_object(request), PERSON_FIELDS, asdict(person))
        before = start_engines()
        changed = state.people.update(person.id, **changes)
        if "default_voice" not in changes:  # a voice the owner sends with new readers is the one they chose for them
            recheck_start_voices(before)
        return JSONResponse(person_row(state.people.get(changed.id) or changed))

    async def revoke_person(request: Request):
        person = guest_of(request)
        state.people.revoke(person.id)
        state.sessions.end_all(person.id)
        state.queue.drop_person(person.id)  # what is live ends, and forget_revoked forgets it then
        for entry in state.queue.entries(person.id):
            forget(entry)  # their finished books leave the queue; the files stay where they are
        return JSONResponse(person_row(person))

    async def get_template(request: Request):
        return JSONResponse(state.people.template())

    async def put_template(request: Request):
        changes = settings(await json_object(request), tuple(DEFAULT_TEMPLATE), state.people.template(), template=True)
        before = start_engines()
        state.people.set_template(**changes)
        if "default_voice" not in changes:
            recheck_start_voices(before)
        return JSONResponse(state.people.template())

    # ---- the order the studio picks a guest's reader in (reader choice, owner decision 2026-12-03) -----------------
    async def get_reader_order(request: Request):
        return JSONResponse({"order": state.people.reader_order()})

    async def put_reader_order(request: Request):
        from folivox.pipeline import is_cloud

        order = (await json_object(request)).get("order")
        local = [n for n in ENGINES.names() if not is_cloud(n)]
        if (not isinstance(order, list) or not all(isinstance(x, str) and x in local for x in order)
                or len(set(order)) != len(order)):
            raise ApiError(READER_ORDER_BAD, 400)
        before = start_engines()
        saved = state.people.set_reader_order(order)
        recheck_start_voices(before)
        return JSONResponse({"order": saved})

    # ---- a reader's licence, as a guest accepts it once before their first book with it --------------------------
    def terms_of(request: Request) -> tuple[Person, object]:
        """The person asking and the licence named; a guest only sees the terms of a reader they were given."""
        p = person_of(request)
        lic = builds.load().licences.get(request.path_params["licence_id"])
        if lic is None:
            raise ApiError("Not found", 404)
        if p.id != OWNER_ID and not any((t := builds.guest_terms(e)) is not None and t.id == lic.id for e in p.engines):
            raise ApiError(TERMS_NOT_YOURS, 403)
        return p, lic

    def accepted_record(p: Person, lic) -> dict | None:
        rec = p.terms.get(lic.id) if p.id != OWNER_ID and isinstance(p.terms, dict) else None
        return rec if isinstance(rec, dict) and licences.is_accepted(lic, {lic.id: rec}) else None

    async def get_terms(request: Request):
        p, lic = terms_of(request)
        try:
            text = await asyncio.to_thread(licences.fetch_text, lic)  # the pinned file, checked against its hash
        except licences.LicenceMismatch as e:  # the vendor's file changed: only a catalog update helps
            diag.event("licence text does not match the catalog; guests can't accept it", level=30, licence=lic.id,
                       error=str(e))
            raise ApiError(TERMS_MISMATCH, 503) from None
        except licences.LicenceError as e:
            diag.event("licence text could not be fetched", level=30, licence=lic.id, error=str(e))
            raise ApiError(TERMS_UNAVAILABLE, 503) from None
        rec = accepted_record(p, lic)
        # no list of the readers it covers: their model names are for Details only (review M6)
        return JSONResponse({"id": lic.id, "name": lic.name, "version": lic.version, "sha256": lic.text_sha256,
                             "text": text, "notice": licences.NOTICE.get(lic.id),
                             "attribution": licences.ATTRIBUTION, "page": lic.page, "accepted": rec is not None,
                             "accepted_at": rec["accepted_at"] if rec else None})

    async def accept_terms(request: Request):
        p, lic = terms_of(request)
        if p.id == OWNER_ID:
            raise ApiError(OWNER_ACCEPTS_CLASSIC)
        if (await json_object(request)).get("sha256") != lic.text_sha256:
            raise ApiError(TERMS_CHANGED, 409)  # not the text this studio shows now
        record = state.people.accept_terms(p.id, lic)
        return JSONResponse({"id": lic.id, "accepted": True, "accepted_at": record["accepted_at"]})

    async def whole_queue(request: Request):
        return JSONResponse({"jobs": await job_items(state.queue.entries(None), False)})

    async def warm_kept(request: Request):
        """The readers kept ready on the card, for the owner's Queue (Wave 2)."""
        return JSONResponse({"kept": await asyncio.to_thread(warm.kept)})

    async def warm_free(request: Request):
        """Free it now: the idle warm readers are drained and stopped."""
        freed = await asyncio.to_thread(warm.free_all)
        state.queue.prestarted = None  # the reader made ready ahead is gone with them (review M11)
        return JSONResponse({"freed": freed})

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
        form = await request.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            raise ApiError("No file in the request")
        data = await f.read()
        if why := media.upload_refusal(len(data), "File"):
            raise ApiError(why, 413)
        try:
            summary = await asyncio.to_thread(state.core.store_book, data, f.filename or "", salt_of(request))
        except ApiError as e:
            if for_guest(request) and str(e).startswith("Cannot read the book"):  # the reader's own words follow
                raise ApiError(plain.BOOK_UNREADABLE, e.status) from None
            raise
        return own(request, summary)

    async def paste_text(request: Request):
        body = await request.json()
        if not isinstance(body, dict):
            raise ApiError("The text is empty")
        text = str(body.get("text") or "").strip()
        if not text:
            raise ApiError("The text is empty")
        if why := media.upload_refusal(len(text.encode("utf-8")), "Text"):
            raise ApiError(why, 413)
        title = media.pasted_title(text, str(body.get("title") or ""))  # the classic page's rule, shared (review I9)
        summary = await asyncio.to_thread(state.core.store_text, title, text, salt_of(request))
        return own(request, summary)

    async def get_book(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        info = state.core.library_read().get(bid)
        if not isinstance(info, dict):
            raise ApiError("Unknown book", 404)
        return JSONResponse(listed(bid, info))

    book_facts_kept: dict[str, tuple[int, float, str]] = {}  # book id -> (file mtime, dialogue share, line)

    def book_facts(book_id: str, entry: dict) -> tuple[float, str]:
        """The book's dialogue share and its comparison line (folivox.ui.reader_pick), kept until its file changes."""
        from folivox.ui import reader_pick

        stamp = entry["path"].stat().st_mtime_ns
        kept = book_facts_kept.get(book_id)
        if kept is None or kept[0] != stamp:
            kept = book_facts_kept[book_id] = (stamp, reader_pick.dialogue_share(entry["book"]),
                                               reader_pick.sample_line(entry["book"]))
        return kept[1], kept[2]

    def book_readers(p: Person, book_id: str, voice: str) -> dict:
        """The studio's pick of reader for this person's book in this voice, the readers to compare (in the owner's
        order, Drama 3 included while its terms are due) and the line they are compared on."""
        from folivox.ui import reader_pick

        env = preflight.studio_env(state)
        entry = state.book(book_id)
        lang = entry["book"].lang or "en"
        chosen = env.voice(p, voice) if voice else None
        found = []
        for caps, why in reader_states(p, env):
            name, runs = caps.name, why is None
            lic = builds.guest_terms(name)
            terms = ("none" if p.id == OWNER_ID or lic is None
                     else "due" if terms_due(p, name) is not None else "accepted")
            # an online reader reads with its own voices: the catalog voice chosen is the local readers' concern
            voice_ok = not caps.local or (chosen is not None and env.voice_reason(chosen, name) is None)
            found.append(reader_pick.Reader(name, runs=runs, speaks=env.speaks(name, lang), terms=terms,
                                            voice_ok=voice_ok, paid=caps.paid))
        order = state.people.reader_order()
        share, line = book_facts(book_id, entry)
        choice = reader_pick.pick(found, order, share)
        return {"pick": asdict(choice) if choice is not None else None,
                "readers": [{"engine": r.name, "terms": r.terms, "paid": r.paid}
                            for r in reader_pick.ordered(found, order)],
                "line": line}

    async def get_book_readers(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        return JSONResponse(await asyncio.to_thread(book_readers, person_of(request), bid,
                                                    request.query_params.get("voice", "")))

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
        person = person_of(request)
        if person.id != OWNER_ID and "preview_chars" in options:  # a guest's preview is the studio's at most
            try:
                options = {**options, "preview_chars": min(int(options["preview_chars"]), media.PREVIEW_CHARS)}
            except (TypeError, ValueError):
                raise ApiError("preview_chars must be a number") from None
        try:
            chapters = [int(n) for n in body.get("chapters") or []]
        except (TypeError, ValueError):
            raise ApiError("chapters must be chapter numbers") from None
        return preflight.Plan(person=person, book_id=book_id, chapters=chapters,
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
        return await submit(request, plan_of(request, await request.json()))

    async def submit(request: Request, plan: preflight.Plan) -> JSONResponse:
        """A plan checked, its cost held from the allowance and queued: a new job, or one tried again."""
        problems, estimate = await checked(plan)
        if any(p.blocking for p in problems):
            return unprocessable(problems)
        options = preflight.applicable_options(plan.engine, plan.options)
        options["tts"] = plan.engine
        if not engine_caps(plan.engine).local:
            options["tts_voice"] = plan.voice  # an online engine's voice is the provider's, not a catalog voice
        info = state.core.library_read().get(plan.book_id)
        label = str(info.get("title") or "") if isinstance(info, dict) else ""
        asked = {"chapters": plan.chapters, "engine": plan.engine, "voice": plan.voice,
                 "options": {k: v for k, v in options.items() if k not in ADDED_OPTIONS}}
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
                and (p["engine"], p["voice"], p["options"]) == (asked["engine"], asked["voice"], asked["options"])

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
                "options": options, "acknowledged": p["confirm_cost"], "kept_voices": person.role == "owner"}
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
        """An ended entry leaves the queue (and queue.json); its files stay. False when it is still live."""
        if not state.queue.remove(entry.id):
            return False
        state.owners.drop("job", entry.id)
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
        return {"chapters": p["chapters"], "engine": p["engine"], "voice": p["voice"], "options": options}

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
        (preflight.LicenceRefused): nothing is held or queued for a reader the person may not use now."""
        p = entry.payload
        preflight.require_licence(state.people.get(entry.pid), p["engine"])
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

    # ---- one change of a journal at a time (review C1, re-review R7) ---------------------------------------------
    # A finished render's journal is its work dir, which a book made again with the same voice shares: what changes
    # it (a re-make, a part made again, a new render) is held while another change of the same journal is live.
    book_lock = threading.RLock()
    after_book: dict[str, list] = {}  # a journal's key -> [(entry id, work, note)] waiting for it to be free
    starting: set[str] = set()  # journals whose change is being queued right now (outside the lock)
    finishing_remakes: dict[str, int] = {}  # a book's entry id -> its re-makes a restart is still finishing (T5)

    def key_of(eid: str) -> str:
        """The journal a finished render's entry uses: its work dir, or the entry itself when it has none."""
        target = state.queue.get(eid)
        work = target.payload.get("work_dir") if target is not None else None
        return str(Path(work).expanduser().resolve()) if work else f"entry:{eid}"

    def live_on(key: str) -> bool:
        """Something that changes this journal is waiting or running, or a re-make of it that ended is still being
        finished (fold forgets it at its end; a restart finishes those a crash left, U4)."""
        owners = [e for e in state.queue.entries(None) if e.kind == "render" and e.state == "done"
                  and not e.payload.get("remake_of") and key_of(e.id) == key]
        for e in state.queue.entries(None):
            of = e.payload.get("remake_of")
            if e.kind != "render" or (e.state not in ("waiting", "running") and not of):
                continue
            if of:
                if key_of(of) == key:
                    return True
            elif e.payload.get("work_dir"):
                if str(Path(e.payload["work_dir"]).expanduser().resolve()) == key:
                    return True
            elif any(o.book_id == e.book_id and o.pid == e.pid for o in owners):  # its work dir is not known yet
                return True
        return False

    def book_busy(eid: str) -> bool:
        return live_on(key_of(eid))

    def mark_held(eids) -> None:
        """What waits for each book, on its entry (queue.json): a restart drops it and says so on the book (N3)."""
        for eid in set(eids):
            target = state.queue.get(eid)
            if target is None:
                continue
            with book_lock:
                notes = [n for items in after_book.values() for e, _, n in items if e == eid and n is not None]
            if notes or target.payload.get("held"):
                state.queue.update_payload(target, held=notes or None)
                state.queue.save()

    def record(eid: str, outcome: str, note: dict) -> None:
        target = state.queue.get(eid)
        if target is not None:
            state.queue.update_payload(target, last_remake={
                "state": outcome, "word": note.get("word", ""), "voice": note.get("voice"),
                "keys": list(note.get("keys") or []), "at": time.time()})

    def when_free(eid: str, work, note: dict | None = None) -> bool:
        """Run ``work`` now when nothing else is changing the book's journal (True), else once that has ended (False).
        The work runs outside the lock: it queues, and the queue and the re-makes take locks of their own. ``note``
        (word, voice, keys): what the book says if the work, held, can't start, or is dropped at a restart."""
        key = key_of(eid)
        with book_lock:
            if live_on(key) or after_book.get(key) or key in starting:
                after_book.setdefault(key, []).append((eid, work, note))
                held = True
            else:
                starting.add(key)
                held = False
        if held:
            mark_held([eid])
            return False
        try:
            work()
        finally:
            with book_lock:
                starting.discard(key)
            run_key(key)  # what arrived while this started; at once when it queued nothing, or ended (N3)
        return True

    def run_key(key: str) -> None:
        while True:
            with book_lock:
                if not after_book.get(key) or live_on(key) or key in starting:
                    if not after_book.get(key):
                        after_book.pop(key, None)
                    return
                eid, work, note = after_book[key].pop(0)
                starting.add(key)
            try:
                mark_held([eid])
                work()
            except preflight.LicenceRefused as e:  # expected: the reader's licence was not accepted meanwhile
                diag.event("held re-make not started: licence", level=30, entry=eid, why=e.problem.code)
                if note is not None:
                    record(eid, "error", note)
            except Exception as e:  # noqa: BLE001 — one held re-make that cannot start does not stop the next
                diag.event("held re-make not started", level=40, exc_info=True, entry=eid)
                if note is not None:  # the person was told it would follow: say it didn't (m2)
                    record(eid, "unpaid" if isinstance(e, OverAllowance) else "error", note)
            finally:
                with book_lock:
                    starting.discard(key)

    def run_waiting(eid: str) -> None:
        run_key(key_of(eid))

    def free_after(entry: Entry, job: Job | None) -> None:
        """A new render of a book ended: what waited for its journal runs (fold does this for re-makes)."""
        if entry.kind != "render" or entry.payload.get("remake_of"):
            return
        with book_lock:
            waiting = list(after_book)
        for key in waiting:
            run_key(key)

    state.queue.ended.append(free_after)

    # a restart forgets what waited (it was in memory): the book says what was not made (review N3)
    for e in state.queue.entries(None):
        notes = e.payload.get("held")
        if notes:
            word = next((n.get("word") for n in notes if n.get("word")), "")
            voice = next((n.get("voice") for n in notes if n.get("voice")), None)
            keys = [k for n in notes if not n.get("word") for k in n.get("keys") or []]
            state.queue.update_payload(e, held=None, last_remake={
                "state": "dropped", "word": word, "voice": voice, "keys": list(dict.fromkeys(keys)), "at": time.time()})
            state.queue.save()

    state.book_busy, state.when_free = book_busy, when_free

    def adopt(entry: Entry, target: Entry) -> bool:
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
        state.queue.update_payload(target, output=rec, **{k: p[k] for k in ("work_dir", "timings") if k in p})
        state.queue.update_payload(entry, adopted=True)
        state.queue.save()  # at once, both: a crash now must not leave the old record against the new file (R1), nor
        # a re-make that a restart would take again and fail (T1)
        with state.queue._lock:
            target.job_id = entry.job_id or target.job_id
        missing_cache.pop(target.id, None)
        return True

    def put_plan_back(entry: Entry, keep: bool) -> None:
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

    def fold(entry: Entry, job: Job | None) -> None:
        """A re-make or a retake has ended: when done and whole, its book's own entry takes its output (the download is
        the new version); either way it leaves the list, so the book keeps one row. Cancelled, failed or short, the
        book is as it was: its file, and its journal's plan; the book's entry says what failed (review I7). Every
        step runs whatever an earlier one raised, so a re-make always ends and nothing stays held (review N1)."""
        original = entry.payload.get("remake_of")
        if not original or entry.state not in ("done", "error", "cancelled"):
            return
        outcome = entry.state
        target = state.queue.get(original)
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
                state.queue.update_payload(entry, work_dir=target.payload["work_dir"])

        def take_over() -> None:
            nonlocal outcome, taken
            if outcome != "done":
                return
            if target is not None and adopt(entry, target):
                taken = True
            else:
                outcome = "error"

        step("work dir", own_work_dir)
        step("adopt", take_over)
        if outcome != "done" and entry.payload.get("output"):
            step("discard", lambda: outputs.discard(Path(entry.payload["output"]["path"])))
        box = entry.payload.get("outbox")
        if box and outcome == "done" and target is not None:  # its chapters go out once its file is the book's (R6)
            step("deliver", lambda: deliver_or_keep(target, box))
        if box and outcome != "done":
            step("staged", lambda: outputs.discard(Path(box["staged"])))
        step("plan", lambda: put_plan_back(entry, keep=outcome == "done"))

        def say() -> None:
            what = entry.payload.get("remake") or {}
            state.queue.update_payload(target, last_remake=None if outcome == "done" else {
                "state": outcome, "word": what.get("word", ""), "voice": what.get("voice"),
                "keys": entry.payload.get("retake_keys") or [], "at": time.time()})

        if target is not None:
            step("last re-make", say)
        for hook in getattr(state, "remake_ended", []):
            step("hook", lambda hook=hook: hook(entry, outcome))
        try:
            forget(entry)
        finally:
            run_waiting(original)
            state.queue.wake()  # a new render of the book may have waited for this (U3)

    retry_timer: list = []

    def deliver_or_keep(target: Entry, box: dict) -> None:
        """Deliver a re-make's staged chapters; when that fails (a full or offline share), they stay aside, the book
        notes it, and they are tried again later: the book itself has changed and is not undone (re-review U2)."""
        try:
            deliver_staged(Path(box["staged"]), Path(box["folder"]))
        except Exception:  # noqa: BLE001 — tried again
            diag.event("re-make's chapters not delivered; tried again later", level=30, exc_info=True,
                       entry=target.id)
            state.queue.update_payload(target, delivery=box)
            state.queue.save()
            later()
            return
        if target.payload.get("delivery"):
            state.queue.update_payload(target, delivery=None)
            state.queue.save()

    def later() -> None:
        if not retry_timer:
            t = threading.Timer(DELIVERY_RETRY_SECONDS, retry_deliveries)
            t.daemon = True
            retry_timer.append(t)
            t.start()

    def retry_deliveries() -> None:
        """Every book whose re-make's chapters wait to be delivered: tried again."""
        retry_timer.clear()
        for e in state.queue.entries(None):
            box = e.payload.get("delivery")
            if box:
                deliver_or_keep(e, box)

    state.retry_deliveries = retry_deliveries

    def held_render(e: Entry) -> bool:
        """A new render of a book waits while a re-make of it is still being finished: they share the journal (U3)."""
        if e.kind != "render" or e.payload.get("remake_of"):
            return False
        for x in state.queue.entries(None):
            of = x.payload.get("remake_of")
            if of and x.state in ("done", "error", "cancelled"):
                t = state.queue.get(of)
                if t is not None and t.book_id == e.book_id and t.pid == e.pid:
                    return True
        return False

    state.queue.hold = held_render

    state.queue.ended.append(fold)

    # what a crash left (re-review R1, R4, R9, T2, T5): re-makes that ended but were not folded (killed between their
    # end and the save) are folded in the background, so the studio answers at once, and their books say so until
    # then; the temps beside each book are swept once nothing can still land from them
    leftovers = [e for e in state.queue.entries(None)
                 if e.payload.get("remake_of") and e.state in ("done", "error", "cancelled")]
    for e in leftovers:
        finishing_remakes[e.payload["remake_of"]] = finishing_remakes.get(e.payload["remake_of"], 0) + 1
    books = [e for e in state.queue.entries(None) if (e.payload.get("output") or {}).get("path")
             and not e.payload.get("remake_of") and e.id not in finishing_remakes]
    for e in books:  # where each book's record says it is: quick; where an uploader moved it, below (U5)
        outputs.sweep(Path(e.payload["output"]["path"]))

    def finish_leftovers() -> None:
        for e in leftovers:
            original = e.payload["remake_of"]
            try:
                fold(e, None)
            except Exception:  # noqa: BLE001 — the next one still finishes
                diag.event("left over re-make not finished", level=40, exc_info=True, entry=e.id)
            finally:
                with book_lock:
                    finishing_remakes[original] -= 1
                    done = finishing_remakes[original] <= 0
                    if done:
                        finishing_remakes.pop(original, None)
                if done:
                    target = state.queue.get(original)
                    rec = target.payload.get("output") if target is not None else None
                    if rec and rec.get("path"):
                        outputs.sweep_record(rec)
                    run_waiting(original)

    def after_start() -> None:
        """In the background, so the studio answers at once (T5, U5): the left over re-makes finished, the books an
        uploader moved swept where they are now (a stat of each file in each moved folder), the chapters that could
        not be delivered tried again."""
        finish_leftovers()
        if outputs.moved_dirs():
            for e in books:
                sweep_moved(e)
        retry_deliveries()

    def sweep_moved(e: Entry) -> None:
        """One book swept where an uploader moved it, holding its journal as a change of it does (round 5, V2): a
        re-make of it waits for the sweep (when_free), and the sweep skips a book something is changing, whose
        landing may have its new file beside the book right now (the next start sweeps it)."""
        key = key_of(e.id)
        with book_lock:
            if live_on(key) or after_book.get(key) or key in starting:
                return
            starting.add(key)
        try:
            outputs.sweep_record(e.payload["output"])
        except Exception:  # noqa: BLE001 — the next start tries again
            diag.event("sweep beside a moved book failed", level=30, exc_info=True, entry=e.id)
        finally:
            with book_lock:
                starting.discard(key)
            run_key(key)  # what waited for the sweep

    if leftovers or outputs.moved_dirs() or any(e.payload.get("delivery") for e in state.queue.entries(None)):
        threading.Thread(target=after_start, daemon=True, name="folivox-remake-finish").start()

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
        plan = preflight.Plan(person=person_of(request), book_id=entry.book_id, chapters=list(p["chapters"]),
                              engine=p["engine"], voice=p["voice"], kind=entry.kind, options=dict(p["options"]),
                              confirm_cost=isinstance(body, dict) and body.get("confirm_cost") is True)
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
        ids stay the classic ones, so a reconnect resumes where it left off)."""
        if not for_guest(request):
            return await to_job("job_events")(request)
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
                    shown = plain.event(ev)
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
    def engine_for(person: Person, engine: str) -> str:
        """The engine a voice list is for: the person's default when none is named. One of theirs that the studio
        cannot find (a plugin removed) is not set up, as the preflight says."""
        engine = engine or person.default_engine
        if person.id != OWNER_ID and engine not in person.engines:
            raise ApiError(preflight.ENGINE_NOT_ALLOWED, 403)
        try:
            engine_caps(engine)
        except ProviderError:
            raise ApiError(preflight.ENGINE_NOT_INSTALLED_OWNER if person.id == OWNER_ID
                           else preflight.ENGINE_NOT_INSTALLED, 412) from None
        return engine

    def judged_with(person: Person) -> str:
        """The reader a person's own voice items are judged against (review M15, one lookup): their start reader when it
        reads catalog voices, else the first of the owner's reader order. An online reader reads its own voices."""
        engine = person.default_engine
        try:
            if engine and engine_caps(engine).local:
                return engine
        except ProviderError:  # a start reader no longer installed
            pass
        return state.people.reader_order()[0]

    def voice_item(v: VoiceEntry, engine: str, pid: str) -> dict:
        reason = voice_reason(v, engine, state.owners)
        if reason and pid != OWNER_ID:
            reason = GUEST_REASONS.get(reason, reason)
        holder = None if v.bundled else state.owners.owner_of("voice", v.id)
        if pid != OWNER_ID and holder == OWNER_ID:
            holder = None  # the studio's voice, whoever recorded it: a guest is never told it is the owner's
        return {"id": v.id, "name": v.name, "gender": v.gender, "lang": v.lang,
                "kind": voice_kind(v, state.owners), "mine": holder == pid, "shared": voice_shared(v, state.owners),
                "usable": reason is None,
                "reason": reason, "person": named(holder) if holder else None, "person_id": holder,
                "check": voice_checks.summary(state, v) if pid == OWNER_ID or holder == pid else None}

    def own_list(request: Request) -> list[dict]:
        """The owner's own voices, recorded or designed: the ones that can be shared. Whether a reader can use
        them does not matter here, so the list is made for the owner's reader (judged_with)."""
        engine = judged_with(state.people.owner())
        return [voice_item(v, engine, OWNER_ID) for v in catalog.user()
                if state.owners.owner_of("voice", v.id) == OWNER_ID and voice_kind(v, state.owners) != "public"
                and voice_kind(v, state.owners) != "bundled"]

    async def list_voices(request: Request):
        person = person_of(request)
        if request.query_params.get("own") == "1":
            if person.id != OWNER_ID:
                raise ApiError(OWNERS_ONLY, 403)
            return JSONResponse({"voices": await asyncio.to_thread(own_list, request)})
        engine = engine_for(person, request.query_params.get("engine", ""))
        if not engine_caps(engine).local:  # an online engine reads with its provider's voices, as the classic lists
            request.scope["path_params"] = {**request.path_params, "provider": engine}
            guest = person.id != OWNER_ID
            try:
                rows = json.loads((await state.core.handlers["gen_voices"](request)).body)["voices"]
            except ApiError as e:
                if guest:  # the classic words name keys and settings
                    raise ApiError(plain.service_error(e), e.status) from None
                if e.status == 412:  # no key: the classic words name a setting and a field the new page lacks
                    raise ApiError(preflight.NO_KEY_OWNER, 412) from None
                raise
            if guest:  # the account's own voices (clones, saved designs) are the owner's; guests get the library
                rows = [{k: v for k, v in r.items() if not (k == "preview_url" and str(v).startswith("/"))}
                        for r in rows if not r.get("own")]  # nor a sample played through the classic page
            return JSONResponse({"voices": [
                {**{k: v for k, v in r.items() if k != "own"}, "kind": "preset",
                 "mine": bool(r.get("own")), "usable": True, "reason": None, "person": None,
                 "person_id": None} for r in rows]})

        def items():
            return [voice_item(v, engine, person.id) for v in catalog.all_voices()
                    if voice_visible(v, person.id, state.owners)]

        return JSONResponse({"voices": await asyncio.to_thread(items)})

    def voice_name(raw) -> str:
        return " ".join(str(raw or "").split())[:60]

    def check_name(pid: str, name: str) -> None:
        if not name:
            raise ApiError("Give the voice a name")
        if pid != OWNER_ID and is_public(name):
            raise ApiError(PUBLIC_IS_THE_OWNERS)

    claim_lock = threading.Lock()

    def claim(pid: str, name: str, origin: str) -> str:
        """The id of a person's new voice, held for them before the voice is written, so it is never anyone else's
        even for a moment. An id already in the catalog or on anyone's record is refused, never overwritten."""
        check_name(pid, name)
        vid = voice_id(pid, name)
        with claim_lock:
            if catalog.find(vid) is not None or state.owners.has("voice", vid):
                raise ApiError(NAME_TAKEN, 409)
            state.owners.set("voice", vid, pid, origin=origin)
        return vid

    async def add_voice(request: Request):
        from folivox.qa.asr import ASRUnavailable

        person = person_of(request)
        form = await request.form()
        if form.get("consent") != "true":
            raise ApiError(CONSENT)
        engine = engine_for(person, str(form.get("engine") or ""))
        name = voice_name(form.get("name"))
        token = str(form.get("check") or "")
        if token and voice_checks.draft_entry(state, token, person.id) is None:
            raise ApiError("Not found", 404)
        vid = claim(person.id, name, "recorded")
        if token:  # made from the check that ran while it was being made
            try:
                v, warnings = await asyncio.to_thread(
                    voice_checks.add_from_draft, state, person, token, vid, name=name,
                    gender=str(form.get("gender") or ""), window=str(form.get("window") or ""),
                    transcript=str(form.get("transcript") or ""), engine=engine)
            except KeyError:
                state.owners.drop("voice", vid)
                raise ApiError("Not found", 404) from None
            except ValueError as e:
                state.owners.drop("voice", vid)
                raise ApiError(str(e)) from None
            except BaseException:
                state.owners.drop("voice", vid)
                raise
            if for_guest(request):
                warnings = list(dict.fromkeys(plain.voice_warning(w) for w in warnings))
            return JSONResponse({**voice_item(v, engine, person.id), "warnings": warnings})
        try:
            v, warnings = await state.core.save_voice(
                form.get("file"), vid, name=name, gender=str(form.get("gender") or ""),
                lang=str(form.get("lang") or "en"), transcript=str(form.get("transcript") or ""), engine=engine,
                keep_source=True)
        except ASRUnavailable as e:  # no recogniser on this server: the person types what they said
            state.owners.drop("voice", vid)
            raise ApiError(plain.ASR_OFF if for_guest(request) else str(e)) from None
        except BaseException:
            state.owners.drop("voice", vid)
            raise
        if for_guest(request):
            warnings = list(dict.fromkeys(plain.voice_warning(w) for w in warnings))
        state.checks.queue(v.id, person.id)  # a report, never a gate: the voice is added whatever it finds
        return JSONResponse({**voice_item(v, engine, person.id), "warnings": warnings})

    def own_voice(request: Request) -> VoiceEntry:
        """A voice someone added, for its owner (or the studio's) to change; a built-in voice is nobody's."""
        vid = request.path_params["voice_id"]
        require(request, "voice", vid)
        v = next((x for x in catalog.user() if x.id == vid), None)
        if v is None:
            raise ApiError("Not found", 404)
        return v

    async def share_voice(request: Request, body: dict):
        if person_of(request).id != OWNER_ID:
            raise ApiError(OWNERS_ONLY, 403)
        if not isinstance(body["shared"], bool):
            raise ApiError("Say whether the voice is shared")
        v = catalog.find(request.path_params["voice_id"])
        if v is None:
            raise ApiError("Not found", 404)
        if state.owners.owner_of("voice", v.id) != OWNER_ID or v.bundled:
            raise ApiError("Only your own voices can be shared")
        if voice_kind(v, state.owners) in ("public", "bundled"):
            raise ApiError("Only your own voices can be shared")
        state.owners.set_meta("voice", v.id, shared=body["shared"])
        return JSONResponse(voice_item(v, judged_with(state.people.owner()), OWNER_ID))

    async def rename_voice(request: Request):
        body = await request.json()
        if isinstance(body, dict) and "shared" in body:
            return await share_voice(request, body)
        v = own_voice(request)
        name = voice_name(body.get("name") if isinstance(body, dict) else "")
        check_name(state.owners.owner_of("voice", v.id), name)
        v = await asyncio.to_thread(catalog.rename, v.id, name)
        person = person_of(request)
        return JSONResponse(voice_item(v, judged_with(person), person.id))

    async def remove_voice(request: Request):
        v = own_voice(request)
        await asyncio.to_thread(catalog.remove, v.id)
        state.owners.drop("voice", v.id)
        return JSONResponse({"ok": True})

    async def voice_sample(request: Request):
        v = catalog.find(request.path_params["voice_id"])
        if v is None or not voice_visible(v, person_of(request).id, state.owners):
            raise ApiError("Not found", 404)
        return await state.core.handlers["voice_sample"](request)

    # ---- voices made from a description: a generation, queued and paid for like a render ------------------------
    def designer(request: Request) -> Person:
        person = person_of(request)
        if not person.may_design:
            raise ApiError(plain.DESIGN_OFF, 403)
        return person

    def design_of(person: Person, body) -> tuple[dict, float | None]:
        """What a description asks for, at the cheapest provider with a key that accepts it: the classic
        generation's body, and its price (None: the provider publishes none). A guest reads why nobody accepts it in
        plain words."""
        from folivox import lang as languages
        from folivox.voicegen.cloud import cloud_providers
        from folivox.voices.design import safe_texts

        if not isinstance(body, dict):
            raise ApiError("The request body must be a JSON object")
        guest = person.id != OWNER_ID
        try:
            lang = languages.get(str(body.get("lang") or "en")).code
        except ValueError as e:
            raise ApiError(plain.DESIGN_LANGUAGE if guest else str(e)) from None
        texts = safe_texts(lang)[:1]  # what each candidate says
        if not texts:
            raise ApiError(plain.DESIGN_LANGUAGE)
        ask = {"mode": "design", "lang": lang, "texts": texts, "takes": DESIGN_TAKES,
               "description": str(body.get("description") or "")}
        offers, refusals = [], []
        for cls in cloud_providers().values():  # in the registry's order: the first of equal prices wins
            ks = media.key_state(cls)
            if "design" in cls.modes and lang in cls.languages and (ks["key_in_env"] or ks["key_saved"]):
                gen = {**ask, "provider": cls.name}
                try:
                    offers.append((gen, state.core.gen_cost(state.core.gen_params(gen))["usd"]))
                except ApiError as e:  # this provider refuses the body (a text longer than it takes): the next
                    refusals.append(e)
        if not offers and refusals:
            first = refusals[0]
            raise ApiError(plain.design_refusal(str(first)) if guest else str(first), first.status)
        if not offers:
            raise ApiError(preflight.NO_KEY if guest else preflight.NO_KEY_OWNER, 412)
        return min(offers, key=lambda o: (o[1] is None, o[1] or 0.0))

    async def design_estimate(request: Request):
        person = designer(request)
        gen, usd = design_of(person, await request.json())
        return JSONResponse({"usd": usd, "provider": gen["provider"]})

    async def design_voice(request: Request):
        person = designer(request)
        body = await request.json()
        gen, usd = design_of(person, body)
        confirmed = isinstance(body, dict) and body.get("confirm_cost") is True
        problems = preflight.spend_problems(person, usd, confirmed, state.ledger.left(person))
        if problems:
            return unprocessable(problems)
        label = f"Voice: {voice_name(gen['description'])[:40]}"
        rid = None
        if usd:
            try:
                rid = state.ledger.reserve(person, usd, label)
            except OverAllowance as e:
                return unprocessable([preflight.over_allowance(usd, e.left)])
        entry = enqueue(person.id, "voice", label, "", {"gen": gen, "rid": rid, "usd": usd})
        return JSONResponse(job_item(entry, for_guest(request)), status_code=202)

    def start_design(entry: Entry) -> Job:
        person = state.people.get(entry.pid)
        if person is None or person.revoked or not person.may_design:
            raise ValueError(plain.DESIGN_OFF)
        guest = person.id != OWNER_ID
        try:
            return state.core.gen_launch(state.core.gen_params(entry.payload["gen"]), "",
                                         plain.service_error if guest else None)
        except ApiError as e:  # a RuntimeError (another job started first) passes: the entry waits again
            if not guest:
                raise
            raise ValueError(plain.service_error(e)) from e

    state.queue.register("voice", start_design)

    def made(request: Request):
        """The generation a person's design entry became, once its takes are there."""
        entry = entry_of(request)
        if entry.kind != "voice":
            raise ApiError("Not found", 404)
        job = state.gen_jobs.get(entry.job_id) if entry.job_id else None
        if job is None or not job.takes:
            raise ApiError("The voices aren't made yet", 409)
        return entry, job

    async def design_take(request: Request):
        _, job = made(request)
        i = request.path_params["i"]
        if not 0 <= i < len(job.takes):
            raise ApiError("Unknown take", 404)
        request.scope["path_params"] = {**request.path_params, "job_id": job.id, "name": job.takes[i]["name"]}
        return await state.core.handlers["gen_take"](request)

    async def keep_design(request: Request):
        entry, job = made(request)
        if entry.payload.get("kept"):
            raise ApiError("This voice is already kept.", 409)
        body = await request.json()
        if not isinstance(body, dict):
            raise ApiError("The request body must be a JSON object")
        i = body.get("take")
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(job.takes):
            raise ApiError("Pick one of the voices made", 404)
        name = voice_name(body.get("name"))
        vid = claim(entry.pid, name, "designed")  # the voice is its maker's, whoever keeps it
        try:
            v = await asyncio.to_thread(state.core.gen_keep, job, job.takes[i]["name"], vid, name=name,
                                        gender=str(body.get("gender") or ""), lang="")
        except BaseException:
            state.owners.drop("voice", vid)
            raise
        # voice entries are not kept, so the mark lives as long as the entry does
        state.queue.update_payload(entry, kept=vid)
        person = person_of(request)
        return JSONResponse(voice_item(v, judged_with(person), person.id))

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

    def delegate(name: str):
        async def handler(request: Request):
            require(request, "book", request.path_params["book_id"])
            return await state.core.handlers[name](request)
        return handler

    out = [*voice_checks.routes(ApiError, state, submit=submit, voice_item=voice_item),  # before /voices/{voice_id}
           Route("/api/v2/me", me),
           Route("/api/v2/people", owners(list_people)),
           Route("/api/v2/people", owners(invite), methods=["POST"]),
           Route("/api/v2/people/template", owners(get_template)),
           Route("/api/v2/people/template", owners(put_template), methods=["PUT"]),
           Route("/api/v2/people/{person_id}/link", owners(reissue), methods=["POST"]),
           Route("/api/v2/people/{person_id}", owners(change_person), methods=["PATCH"]),
           Route("/api/v2/people/{person_id}", owners(revoke_person), methods=["DELETE"]),
           Route("/api/v2/readers/order", owners(get_reader_order)),
           Route("/api/v2/readers/order", owners(put_reader_order), methods=["PUT"]),
           Route("/api/v2/terms/{licence_id}", get_terms),
           Route("/api/v2/terms/{licence_id}", accept_terms, methods=["POST"]),
           Route("/api/v2/queue", owners(whole_queue)),
           Route("/api/v2/warm", owners(warm_kept)),
           Route("/api/v2/warm/free", owners(warm_free), methods=["POST"]),
           Route("/api/v2/books", list_books),
           Route("/api/v2/books", upload_book, methods=["POST"]),
           Route("/api/v2/books/text", paste_text, methods=["POST"]),
           Route("/api/v2/books/{book_id}", get_book),
           Route("/api/v2/books/{book_id}/readers", get_book_readers),
           Route("/api/v2/books/{book_id}", remove_book, methods=["DELETE"]),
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
           Route("/api/v2/voices", list_voices),
           Route("/api/v2/voices", add_voice, methods=["POST"]),
           Route("/api/v2/voices/design/estimate", design_estimate, methods=["POST"]),
           Route("/api/v2/voices/design", design_voice, methods=["POST"]),
           Route("/api/v2/voices/design/{entry_id}/takes/{i:int}", design_take),
           Route("/api/v2/voices/design/{entry_id}/keep", keep_design, methods=["POST"]),
           Route("/api/v2/voices/{voice_id}", rename_voice, methods=["PATCH"]),
           Route("/api/v2/voices/{voice_id}", remove_voice, methods=["DELETE"]),
           Route("/api/v2/voices/{voice_id}/sample", voice_sample)]
    for suffix, method, name in BOOK_HANDLERS:
        out.append(Route(f"/api/v2/books/{{book_id}}{suffix}", delegate(name), methods=[method]))
    return out
