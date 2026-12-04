"""People, their template and the reader order (the owner's), a reader's licence, /me, and the owner's queue and
warm readers."""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from math import isfinite
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox import diag
from folivox.tts import ENGINES, builds, licences
from folivox.ui import media, preflight, warm
from folivox.ui.capabilities import (
    engine_caps,
    terms_due,
)
from folivox.ui.people import DEFAULT_TEMPLATE, OWNER_ID, Person
from folivox.ui.sessions import person_of
from folivox.ui.v2.common import (
    OWNER_ACCEPTS_CLASSIC,
    PERSON_FIELDS,
    READER_ORDER_BAD,
    TERMS_CHANGED,
    TERMS_MISMATCH,
    TERMS_NOT_YOURS,
    TERMS_UNAVAILABLE,
    owner_only_grant,
)

LOCAL_FRAGMENT_CHARS = 300  # a local reader's own fragment length (pipeline.chunk_options)
LOCAL_MAX_CHARS = 600  # the longest the owner may ask a local reader for (pipeline caps local Fish there too)


def owner_reader_facts(name: str) -> dict:
    """What the owner's More options needs of a reader: its own fragment length, its limits (per model, for an online
    reader) and an online reader's models with their price an hour, as the classic page lists them."""
    from folivox.pipeline import is_cloud
    from folivox.tts.cloud import CHARS_PER_SECOND, generator_class

    if not is_cloud(name):
        return {"fragment_chars": LOCAL_FRAGMENT_CHARS, "max_chars": LOCAL_MAX_CHARS, "model_max_chars": {},
                "models": []}
    cls = generator_class(name)
    hour = CHARS_PER_SECOND * 3600
    models = [{"id": m["id"], "label": m["label"], "note": m.get("note", ""),
               "per_hour": cls.estimate_for(hour, 1, "preset", m["id"]).get("usd")} for m in cls.models]
    return {"fragment_chars": min(cls.fragment_chars, cls.max_chars), "max_chars": cls.max_chars,
            "model_max_chars": dict(getattr(cls, "LIMITS", None) or {}), "models": models}


def build(v2: SimpleNamespace) -> SimpleNamespace:
    """This subject's routes (in v2_routes' order) and what the others use of it."""
    ApiError, state, reader_states = v2.ApiError, v2.state, v2.reader_states
    json_object, owners, forget = v2.json_object, v2.owners, v2.forget
    job_items = v2.job_items

    def design_keyed() -> bool:
        """A provider that makes voices from a description has a key here."""
        from folivox.voicegen.cloud import cloud_providers

        for cls in cloud_providers().values():
            if "design" in cls.modes:
                ks = media.key_state(cls)
                if ks["key_in_env"] or ks["key_saved"]:
                    return True
        return False

    def readers(p: Person) -> list[dict]:
        """The person's readers, each saying whether it can run now and, when not, why (as the preflight says it)."""
        out = []
        for caps, why in reader_states(p, preflight.studio_env(state)):
            fields = asdict(caps)
            lic = builds.guest_terms(caps.name)
            terms = (None if p.id == OWNER_ID or lic is None
                     else {"id": lic.id, "accepted": terms_due(p, caps.name) is None})
            out.append({**fields, "voice_kinds": sorted(fields["voice_kinds"]), "ready": why is None, "why": why,
                        "guests": builds.guest_class(caps.name), "terms": terms,
                        **(owner_reader_facts(caps.name) if p.id == OWNER_ID else {})})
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
    def person_row(p: Person) -> dict:
        from folivox.ui.v2.cast import CAST_SPEND, over_cap_of

        return {**asdict(p), "spent": state.ledger.spent(p), "left": state.ledger.left(p),
                "cast_spent": state.ledger.spent_on(p, CAST_SPEND),  # Characters, on the People page (Ruling 16)
                "cast_over_cap": over_cap_of(state.data_dir, p.id)}  # taken past a cap by a batch that finished late

    def link_to(request: Request, code: str) -> str:
        https = request.url.scheme == "https" or (state.network and request.headers.get("x-forwarded-proto") == "https")
        return f"{'https' if https else 'http'}://{request.url.netloc}/join/{code}"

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

    return SimpleNamespace(routes=[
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
    ])
