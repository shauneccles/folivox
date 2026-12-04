"""Voices: the built-in ones for everyone, a person's own for them alone, and voices made from a description, queued
and paid for like a render."""
from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox import voices as catalog
from folivox.providers import ProviderError
from folivox.tts.consent import is_public
from folivox.ui import media, plain, preflight, voice_checks
from folivox.ui.allowance import OverAllowance
from folivox.ui.capabilities import (
    GUEST_REASONS,
    engine_caps,
    voice_kind,
    voice_reason,
    voice_shared,
    voice_visible,
)
from folivox.ui.jobs import Job
from folivox.ui.ownership import require
from folivox.ui.people import OWNER_ID, Person
from folivox.ui.queue import Entry
from folivox.ui.sessions import person_of
from folivox.ui.v2.common import CONSENT, DESIGN_TAKES, NAME_TAKEN, OWNERS_ONLY, PUBLIC_IS_THE_OWNERS, voice_id
from folivox.voices import VoiceEntry


def build(v2: SimpleNamespace) -> SimpleNamespace:
    """This subject's routes (in v2_routes' order) and what the others use of it."""
    ApiError, state, for_guest = v2.ApiError, v2.state, v2.for_guest
    named, unprocessable, enqueue = v2.named, v2.unprocessable, v2.enqueue
    job_item, entry_of = v2.job_item, v2.entry_of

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
                    raise ApiError(preflight.no_key_owner(engine), 412) from None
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
            raise ApiError(preflight.NO_KEY if guest else preflight.no_key_owner(
                *(c.name for c in cloud_providers().values() if "design" in c.modes)), 412)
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

    return SimpleNamespace(routes=[
        Route("/api/v2/voices", list_voices),
        Route("/api/v2/voices", add_voice, methods=["POST"]),
        Route("/api/v2/voices/design/estimate", design_estimate, methods=["POST"]),
        Route("/api/v2/voices/design", design_voice, methods=["POST"]),
        Route("/api/v2/voices/design/{entry_id}/takes/{i:int}", design_take),
        Route("/api/v2/voices/design/{entry_id}/keep", keep_design, methods=["POST"]),
        Route("/api/v2/voices/{voice_id}", rename_voice, methods=["PATCH"]),
        Route("/api/v2/voices/{voice_id}", remove_voice, methods=["DELETE"]),
        Route("/api/v2/voices/{voice_id}/sample", voice_sample),
    ], voice_item=voice_item)
