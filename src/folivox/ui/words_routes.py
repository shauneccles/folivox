"""The two routes of the "Words to check" section: the list a book needs, and one word's saying."""
from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox.ui import words
from folivox.ui.ownership import require

CLIP_ESTIMATE_CHARS = 20  # the length a word's clip is priced at


def routes(ApiError, state) -> list[Route]:
    names = words.Names()

    def clip_usd(engine: str):
        """What one word costs to hear: 0 on this machine, the provider's price on a paid reader (None: no price)."""
        from folivox.tts import cost
        from folivox.ui.capabilities import engine_caps

        if not engine:
            return 0
        try:
            caps = engine_caps(engine)
        except Exception:  # noqa: BLE001 — an unknown reader name
            raise ApiError("Unknown reader", 400) from None
        if caps.local:
            return 0
        return cost.estimate_with(engine, CLIP_ESTIMATE_CHARS, {"takes": 1, "qa": False}).get("usd")

    def rows_of(book_id: str, show_all: bool) -> dict:
        entry = state.book(book_id)
        owner = state.owners.owner_of("book", book_id)
        found = names.of(book_id, entry["path"], entry["book"])
        return words.words_of(state.data_dir, book_id, owner, entry["book"], found, show_all)

    async def get_words(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        usd = clip_usd(request.query_params.get("engine", ""))
        out = await asyncio.to_thread(rows_of, bid, request.query_params.get("all") == "1")
        return JSONResponse({**out, "clip_usd": usd})

    def save(bid: str, word: str, say: str, scope: str) -> dict:
        state.book(bid)
        owner = state.owners.owner_of("book", bid)
        path = words.person_file(state.data_dir, owner) if scope == "yours" else words.book_file(state.data_dir, bid)
        if say:
            words.check_say(word, say)
        warnings = words.set_entry(path, word, say)
        row = next((r for r in rows_of(bid, True)["words"] if r["word"].lower() == word.lower()), None)
        if row is None:  # a word taken off that was never listed
            heard = word.lower() in words.heard(state.data_dir, bid)
            row = {"word": word, "count": 0, "say": "", "from": None, "heard": heard}
        return {**row, "warnings": warnings}

    async def put_word(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("say", ""), str):
            raise ApiError("say must be text", 400)
        try:
            word = words.check_word(request.path_params["word"])
            if body.get("scope") not in ("yours", "book"):
                raise ApiError(words.SCOPE_BAD, 400)
            out = await asyncio.to_thread(save, bid, word, body.get("say", "").strip(), body["scope"])
        except words.WordError as e:
            raise ApiError(str(e), 400) from None
        return JSONResponse(out)

    return [Route("/api/v2/books/{book_id}/words", get_words),
            Route("/api/v2/books/{book_id}/words/{word}", put_word, methods=["PUT"])]
