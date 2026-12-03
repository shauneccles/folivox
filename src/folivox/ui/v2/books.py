"""A person's books: listed, uploaded or pasted, opened, and the readers to compare for one."""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox.tts import builds
from folivox.ui import media, plain, preflight
from folivox.ui.capabilities import (
    terms_due,
)
from folivox.ui.ownership import require, visible
from folivox.ui.people import OWNER_ID, Person
from folivox.ui.sessions import person_of


def build(v2: SimpleNamespace) -> SimpleNamespace:
    """This subject's routes (in v2_routes' order) and what the others use of it."""
    ApiError, state, for_guest = v2.ApiError, v2.state, v2.for_guest
    salt_of, named, listed = v2.salt_of, v2.named, v2.listed
    reader_states = v2.reader_states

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

    return SimpleNamespace(routes=[
        Route("/api/v2/books", list_books),
        Route("/api/v2/books", upload_book, methods=["POST"]),
        Route("/api/v2/books/text", paste_text, methods=["POST"]),
        Route("/api/v2/books/{book_id}", get_book),
        Route("/api/v2/books/{book_id}/readers", get_book_readers),
        Route("/api/v2/books/{book_id}", remove_book, methods=["DELETE"]),
    ])
