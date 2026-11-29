"""The people-aware API: /api/v2/..., each route checks who owns the book, then calls the classic handler."""
from __future__ import annotations

import asyncio
import re

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox.ui.ownership import require, visible
from folivox.ui.people import OWNER_ID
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
           Route("/api/v2/books/{book_id}", remove_book, methods=["DELETE"])]
    for suffix, method, name in BOOK_HANDLERS:
        out.append(Route(f"/api/v2/books/{{book_id}}{suffix}", delegate(name), methods=[method]))
    return out
