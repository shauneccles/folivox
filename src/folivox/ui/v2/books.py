"""A person's books: listed, uploaded or pasted, opened, and the readers to compare for one."""
from __future__ import annotations

import asyncio
from dataclasses import asdict, replace
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox.tts import ENGINES, builds
from folivox.ui import book_settings, book_summary, media, plain, preflight, tags_routes
from folivox.ui.capabilities import (
    terms_due,
)
from folivox.ui.ownership import require, visible
from folivox.ui.people import OWNER_ID, Person
from folivox.ui.sessions import person_of
from folivox.ui.v2.common import (
    BOOK_BUSY,
    CHOSEN_BAD,
    DEPTH_BAD,
    ENGINE_NOT_YOURS,
    LANGUAGE_UNKNOWN,
    MARKUP_RUNNING,
    OWNERS_ONLY,
    SPEED_BAD,
    STRESS_BAD,
    VOICE_BAD,
    VOICES_BAD,
)
from folivox.ui.v2.jobs import owner_options


def build(v2: SimpleNamespace) -> SimpleNamespace:
    """This subject's routes (in v2_routes' order) and what the others use of it."""
    ApiError, state, for_guest = v2.ApiError, v2.state, v2.for_guest
    salt_of, listed, summary_of = v2.salt_of, v2.listed, v2.summary_of
    reader_states = v2.reader_states

    async def list_books(request: Request):
        lib = state.core.library_read()
        books = [listed(bid, info) for bid, info in lib.items()
                 if isinstance(info, dict) and visible(request, "book", bid)]
        books.sort(key=lambda b: b.get("used", 0), reverse=True)
        return JSONResponse({"books": books})

    def own(request: Request, summary: dict) -> JSONResponse:
        state.owners.set("book", summary["book_id"], person_of(request).id)
        return JSONResponse(summary_of(summary["book_id"], summary))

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

        def read() -> dict:
            book = state.book(bid)["book"]
            return {**listed(bid, info), "cover": state.core.cover_kind(bid), "has_cover": bool(book.cover),
                    **checks_of(request, bid)}

        return JSONResponse(await asyncio.to_thread(read))

    def depth_of(value) -> int:
        if type(value) is not int or value not in book_settings.DEPTHS:
            raise ApiError(DEPTH_BAD)
        return value

    def checks_of(request: Request, bid: str) -> dict:
        """The owner's saved checks for the book (tries and strictness); a guest's answers don't carry them."""
        if person_of(request).id != OWNER_ID:
            return {}
        saved = book_settings.load(state.data_dir, bid)
        return {"takes": saved.takes, "qa_level": saved.qa_level}

    def chapters_at(bid: str, depth: int) -> dict:
        """The book as the Book step shows it: its chapters at this split, its cover, and what the split and language
        controls need (filled in as they come: the language the text reads as, the marked chapters a split leaves
        stale)."""
        book = state.book(bid)["book"]
        summary = book_summary.summary(bid, book, depth, state.core.cover_kind(bid))
        seen, letters = preflight.text_language(state.core.language_use(bid, depth))
        chosen = book_settings.load(state.data_dir, bid).lang is not None  # the person's own choice stands
        detected = None if chosen else preflight.other_language(book.lang, seen, letters)
        return {**summary_of(bid, summary), "depth": depth, "detected": detected,
                "marked_stale": tags_routes.stale_by_split(state, bid, book),
                "marked_stale_names": tags_routes.stale_names_by_split(state, bid, book)}

    async def get_chapters(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        asked = request.query_params.get("depth")
        try:
            depth = depth_of(int(asked)) if asked else book_settings.load(state.data_dir, bid).depth
        except ValueError:
            raise ApiError(DEPTH_BAD) from None
        return JSONResponse({**await asyncio.to_thread(chapters_at, bid, depth), **checks_of(request, bid)})

    def reader_of(request: Request, body: dict) -> dict:
        """The reader, voice and speed in a settings body, checked: only those it names (null clears one). A reader must
        be one of the person's (any known one for the owner)."""
        out = {}
        if "engine" in body:
            engine, p = body["engine"], person_of(request)
            if engine is not None and (not isinstance(engine, str) or engine not in ENGINES.names()
                                       or (p.id != OWNER_ID and engine not in p.engines)):
                raise ApiError(ENGINE_NOT_YOURS)
            out["engine"] = engine
        if "voice" in body:
            voice = body["voice"]
            if voice is not None and (not isinstance(voice, str) or not voice.strip()):
                raise ApiError(VOICE_BAD)
            out["voice"] = voice
        if "speed" in body:
            speed = body["speed"]
            if speed is not None and not book_settings.is_speed(speed):
                raise ApiError(SPEED_BAD)
            out["speed"] = None if speed is None else float(speed)
        return out

    async def put_settings(request: Request):
        """The book's split, language and voices, saved for it: the preflight and the render read them from here on."""
        from folivox import lang as languages

        bid = request.path_params["book_id"]
        require(request, "book", bid)
        body = await v2.json_object(request)
        now = book_settings.load(state.data_dir, bid)
        depth = depth_of(body["depth"]) if "depth" in body else now.depth
        lang = now.lang
        if "lang" in body:
            try:
                lang = languages.get(body["lang"]).code if isinstance(body["lang"], str) else None
            except ValueError:
                lang = None
            if lang is None:
                raise ApiError(LANGUAGE_UNKNOWN)
        voices = body.get("voices", now.voices)  # one voice, or the book's cast
        if voices not in book_settings.VOICES:
            raise ApiError(VOICES_BAD)
        checks = {k: body[k] for k in ("takes", "qa_level") if k in body}  # the owner's, for a hard text
        if checks and person_of(request).id != OWNER_ID:
            raise ApiError(OWNERS_ONLY, 403)
        try:
            owner_options({k: v for k, v in checks.items() if v is not None})
        except ValueError as e:
            raise ApiError(str(e)) from None
        stress = body.get("stress", now.stress)  # Russian reading aids, anyone's on their own book
        if stress is not None and (not isinstance(stress, str) or stress not in book_settings.STRESS):
            raise ApiError(STRESS_BAD)
        reading = reader_of(request, body)  # the reader, voice and speed, anyone's on their own book
        chosen = body.get("chosen")  # the chapters chosen at the old split, carried to the new one
        if chosen is not None and (not isinstance(chosen, list) or any(type(n) is not int for n in chosen)):
            raise ApiError(CHOSEN_BAD)

        if depth != now.depth:
            task = getattr(state, "markup_tasks", {}).get(bid)
            if task is not None and task.state == "running":
                raise ApiError(MARKUP_RUNNING, 409)

        def save() -> dict:
            book = state.book(bid)["book"]
            if depth != now.depth:
                tags_routes.follow_split(state, bid, depth)
            book_settings.save(state.data_dir, bid, replace(now, depth=depth, lang=lang, voices=voices, stress=stress,
                                                                       **checks, **reading))
            if lang:
                book.lang = lang
            out = {**chapters_at(bid, depth), **checks_of(request, bid)}
            if chosen is not None:
                out["chosen"], out["grew"] = book_settings.carried(book, chosen, now.depth, depth)
            return out

        return JSONResponse(await asyncio.to_thread(save))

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
        # a render waiting for it would fail later on a book that is gone; one running needs its file now
        if any(e.book_id == bid and e.state in ("waiting", "running") for e in state.queue.entries(None)) \
                or any(j.book_id == bid for j in state.manager.running_jobs()):
            raise ApiError(BOOK_BUSY, 409)
        out = await state.core.handlers["remove_book"](request)
        state.owners.drop("book", bid)
        return out

    return SimpleNamespace(routes=[
        Route("/api/v2/books", list_books),
        Route("/api/v2/books", upload_book, methods=["POST"]),
        Route("/api/v2/books/text", paste_text, methods=["POST"]),
        Route("/api/v2/books/{book_id}", get_book),
        Route("/api/v2/books/{book_id}/readers", get_book_readers),
        Route("/api/v2/books/{book_id}/chapters", get_chapters),
        Route("/api/v2/books/{book_id}/settings", put_settings, methods=["PUT"]),
        Route("/api/v2/books/{book_id}", remove_book, methods=["DELETE"]),
    ])
