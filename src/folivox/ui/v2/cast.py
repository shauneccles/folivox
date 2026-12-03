"""The cast of a book (Characters, phase 2): who speaks in it and in which voice, Everyone else's voice, the voices
the owner kept in a provider account and shares, and the run that finds who speaks, paid from a guest's allowance."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox import markup as mk
from folivox import markup_llm as ml
from folivox import voices as catalog
from folivox.ui import book_settings, markup_routes, preflight, tags_routes
from folivox.ui.capabilities import saved_voice_key
from folivox.ui.ownership import require
from folivox.ui.people import OWNER_ID, Person
from folivox.ui.sessions import person_of
from folivox.ui.v2.common import MARKUP_RUNNING, OWNERS_ONLY

ONLY_BOOK_OWNER = "Only the book's owner can change its cast or find who speaks in it."
VOICE_NOT_YOURS = "Pick one of your voices, a shared one or a built-in one."
MINOR_LINES = 3  # fewer lines than this: a minor character, read by Everyone else unless given a voice
GENDERS = ("f", "m", "n", "")
RUN_TASKS = ("preview", "best")  # the markup task's runs that find who speaks (the cast run)


def build(v2: SimpleNamespace) -> SimpleNamespace:
    ApiError, state, json_object = v2.ApiError, v2.state, v2.json_object

    def seen(request: Request) -> tuple[str, Person]:
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        return bid, person_of(request)

    def own(request: Request) -> tuple[str, Person]:
        """The book and the person asking, who must be its owner: 404 for a book they can't see, 403 for the studio's
        owner on a guest's book (each person finds who speaks in their own books, and casts them)."""
        bid, person = seen(request)
        if state.owners.owner_of("book", bid) != person.id:
            raise ApiError(ONLY_BOOK_OWNER, 403)
        return bid, person

    def running(bid: str) -> bool:
        t = getattr(state, "markup_tasks", {}).get(bid)
        return t is not None and t.state == "running"

    def voice_name(voice: str) -> str:
        if not voice:
            return ""
        if voice.startswith("fish:"):
            from folivox.tts import saved

            kept = saved.find("fish", voice.removeprefix("fish:"))
            return kept["name"] if kept else voice.removeprefix("fish:")
        v = catalog.find(voice)
        return v.name if v else ""

    def bible_of(bid: str) -> ml.Bible:
        f = markup_routes.book_files(state, bid)[0]
        try:
            return ml.Bible.load(f) if f.is_file() else ml.Bible()
        except ml.LLMError:
            return ml.Bible()

    def run_snapshot(bid: str, person: Person) -> dict:
        t = getattr(state, "markup_tasks", {}).get(bid)
        if t is None or t.task not in RUN_TASKS:
            return {"state": "idle"}
        snap = t.snapshot()
        keep = ("state", "task", "stage", "done", "total", "stats", "reason", "spent")
        if person.id == OWNER_ID:
            keep += ("message",)  # a guest reads no model's words (they may name it)
        return {k: snap[k] for k in keep if k in snap}

    def cast_of(bid: str, person: Person) -> dict:
        saved_now = book_settings.load(state.data_dir, bid)
        chapters = state.book(bid)["book"].chapters(saved_now.depth)
        bp, mp, _ = markup_routes.book_files(state, bid)
        try:
            markup = mk.Markup.load(mp) if mp.is_file() else mk.Markup(depth=saved_now.depth)
        except (mk.MarkupError, OSError, ValueError):
            markup = mk.Markup(depth=saved_now.depth)
        bound, _ = mk.bind(markup, chapters)
        lines: dict[int, int] = {}
        for cm in bound.chapters.values():
            for s in cm.spans:
                lines[s.speaker] = lines.get(s.speaker, 0) + 1
        bible = bible_of(bid)
        people = {c.id: c for c in bible.characters if c.id and not c.shared}
        rows = []
        for sp in markup.speakers:
            if not sp.id:
                continue
            c = people.get(sp.id)
            n = lines.get(sp.id, 0)
            rows.append({"id": sp.id, "name": sp.name, "aliases": list(c.aliases) if c else list(sp.aliases),
                         "gender": (c.gender if c else sp.gender) or "", "age": c.age if c else "",
                         "unsure": c.unsure() if c else ["gender", "age"], "shared": bool(c and c.shared),
                         "voice": sp.voice, "voice_name": voice_name(sp.voice), "lines": n, "minor": n < MINOR_LINES})
        rows.sort(key=lambda r: (-r["lines"], r["id"]))
        ee = saved_now.everyone_else
        return {"everyone_else": {"voice": ee, "voice_name": voice_name(ee), "narrator": not ee},
                "characters": rows, "unassigned": len(bible.unassigned()),
                "voices_needed": bible.voices_needed() if bible.characters else 0,
                "doubts": sum(len(cm.review) for cm in bound.chapters.values()),
                "stale": len(mk.stale_chapters(markup, chapters)), "run": run_snapshot(bid, person),
                "first_run": not bp.is_file()}

    async def get_cast(request: Request):
        bid, person = seen(request)
        return JSONResponse(await asyncio.to_thread(cast_of, bid, person))

    def checked_voice(person: Person, body: dict) -> str | None:
        if "voice" not in body:
            return None
        voice = body["voice"]
        if not isinstance(voice, str) or not preflight.castable(person, voice, preflight.studio_env(state)):
            raise ApiError(VOICE_NOT_YOURS)
        return voice.strip()

    async def patch_speaker(request: Request):
        bid, person = own(request)
        sid = request.path_params["speaker"]
        body = await json_object(request)
        name, gender, age = body.get("name"), body.get("gender"), body.get("age")
        if name is not None and (not isinstance(name, str) or not name.strip() or len(name.strip()) > 60):
            raise ApiError("A name is 1 to 60 characters")
        if gender is not None and gender not in GENDERS:
            raise ApiError("gender must be f, m, n or empty")
        if age is not None and (not isinstance(age, str) or len(age) > 30):
            raise ApiError("age must be a short text")
        if running(bid):
            raise ApiError(MARKUP_RUNNING, 409)
        voice = await asyncio.to_thread(checked_voice, person, body)
        engine = request.query_params.get("engine") or person.default_engine

        def change() -> dict:
            def on_markup(m: mk.Markup):
                sp = m.speaker(sid)
                if sp is None or not sid:
                    raise ApiError("Not found", 404)
                if name is not None:
                    sp.name = name.strip()
                if voice is not None:
                    sp.voice = voice
                return sp.name, sp.voice

            now_name, now_voice = tags_routes.change_markup(state, bid, on_markup)
            if gender is not None or age is not None or name is not None:
                bp = markup_routes.book_files(state, bid)[0]
                bible = bible_of(bid)
                c = next((x for x in bible.characters if x.id == sid and not x.shared), None)
                if c is None:
                    c = ml.Character(name=now_name, id=sid)
                    bible.characters.append(c)
                if name is not None:
                    c.name = now_name
                for what, value in (("gender", gender), ("age", age)):
                    if value is not None:
                        markup_routes.correct_character(c, what, value)
                bp.parent.mkdir(parents=True, exist_ok=True)
                bible.save(bp)
            try:
                warning = preflight.speaker_voice_why(person, engine, now_name, now_voice,
                                                      preflight.studio_env(state))
            except Exception:  # noqa: BLE001 — an engine the studio doesn't have: no reader to warn about
                warning = None
            return {"id": sid, "name": now_name, "voice": now_voice, "voice_name": voice_name(now_voice),
                    "warning": warning}

        return JSONResponse(await asyncio.to_thread(change))

    async def patch_everyone_else(request: Request):
        bid, person = own(request)
        body = await json_object(request)
        if "voice" not in body:
            raise ApiError(VOICE_NOT_YOURS)
        voice = await asyncio.to_thread(checked_voice, person, body)
        now = book_settings.load(state.data_dir, bid)
        book_settings.save(state.data_dir, bid, replace(now, everyone_else=voice))
        return JSONResponse({"voice": voice, "voice_name": voice_name(voice), "narrator": not voice})

    async def kept_voices(request: Request):
        """The voices the owner kept in a provider account: every one for the owner, with whether it is shared; the
        shared ones for a guest."""
        from folivox.tts import saved

        person = person_of(request)
        engine = request.query_params.get("engine") or "fish"
        out = []
        for v in saved.listing(engine):
            shared = state.owners.meta("voice", saved_voice_key(engine, v["id"])).get("shared") is True
            if person.id == OWNER_ID or shared:
                out.append({"id": v["id"], "name": v.get("name", ""), "shared": shared})
        return JSONResponse({"voices": out})

    async def share_kept_voice(request: Request):
        from folivox.tts import saved

        if person_of(request).id != OWNER_ID:
            raise ApiError(OWNERS_ONLY, 403)
        engine, vid = request.path_params["engine"], request.path_params["voice_id"]
        body = await json_object(request)
        if not isinstance(body.get("shared"), bool):
            raise ApiError("Say whether the voice is shared")
        if saved.find(engine, vid) is None or saved.find(engine, vid)["id"] != vid:
            raise ApiError("Not found", 404)
        state.owners.set_meta("voice", saved_voice_key(engine, vid), shared=body["shared"])
        return JSONResponse({"id": vid, "shared": body["shared"]})

    routes = [Route("/api/v2/books/{book_id}/cast", get_cast),
              Route("/api/v2/books/{book_id}/cast/everyone-else", patch_everyone_else, methods=["PATCH"]),
              Route("/api/v2/books/{book_id}/cast/{speaker:int}", patch_speaker, methods=["PATCH"]),
              Route("/api/v2/kept-voices", kept_voices),
              Route("/api/v2/kept-voices/{engine}/{voice_id}", share_kept_voice, methods=["PATCH"])]
    return SimpleNamespace(routes=routes)
