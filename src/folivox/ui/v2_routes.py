"""The people-aware API: /api/v2/..., each route checks who owns the book, then calls the classic handler."""
from __future__ import annotations

import asyncio
import re
from dataclasses import asdict

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox.ui import preflight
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

    async def run_preflight(request: Request):
        plan = plan_of(request, await request.json())
        def run():
            state.book(plan.book_id)  # 404 for a book that is gone
            return preflight.check(plan, preflight.studio_env(state))

        problems, estimate = await asyncio.to_thread(run)
        return JSONResponse({"problems": [asdict(p) for p in problems], "estimate": asdict(estimate)})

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
           Route("/api/v2/preflight", run_preflight, methods=["POST"])]
    for suffix, method, name in BOOK_HANDLERS:
        out.append(Route(f"/api/v2/books/{{book_id}}{suffix}", delegate(name), methods=[method]))
    return out
