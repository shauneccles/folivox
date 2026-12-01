"""The routes behind "Hear it in the book" in Words to check: the sentences of a book that use a word (each named by
an id the clip route takes, so the browser never sends book text), the readings to choose from by ear, more like a
pick, and the syllable chips of Fine-tune. A reading travels as ARPAbet ("HH IH0 F IY1 S T AH0 S"); a person only
ever sees its respelling.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox.qa.phonemes import Unavailable
from folivox.text import candidates, readings
from folivox.text.uses import choose_in, uses
from folivox.ui import words
from folivox.ui.ownership import require
from folivox.ui.people import OWNER_ID
from folivox.ui.sessions import person_of

ENGLISH_ONLY = "Choosing by ear works for English words for now."
ONE_WORD = "Choosing by ear works for one word at a time."
NO_ESPEAK = "This needs espeak-ng on the studio's computer."  # the owner's words; a guest gets NOT_SET_UP
NOT_SET_UP = "Choosing by ear isn't set up on this studio yet."
TOO_LONG = "That word is too long to pick by ear."
RUN: Callable[[str], str] | None = None  # espeak-ng's output for a word; None runs the program (tests record it)
HEARD_LIMIT = 200


def _fits(r: readings.Reading) -> bool:
    """Whether a reading could be saved: its sounds and its respelling within what a save takes."""
    return len(readings.to_arpabet(r)) <= words.SOUNDS_LIMIT and len(readings.respell(r)) <= words.SAY_LIMIT


def _choice(r: readings.Reading) -> dict:
    return {"say": readings.respell(r), "phonemes": readings.to_arpabet(r), "hint": readings.hint(r, RUN),
            "loud": readings.loud(r)}


def routes(ApiError, state) -> list[Route]:
    def word_of(request: Request) -> tuple[str, object]:
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        try:
            word = words.check_word(request.path_params["word"])
        except words.WordError as e:
            raise ApiError(str(e), 400) from None
        return word, state.book(bid)["book"]

    def english(request: Request) -> str:
        """The word, when it can be chosen by ear: one English word (raises ApiError otherwise)."""
        word, book = word_of(request)
        if not (book.lang or "en").lower().startswith("en"):
            raise ApiError(ENGLISH_ONLY, 409)
        if len(word.rstrip("*").split()) != 1:
            raise ApiError(ONE_WORD, 409)
        return word.rstrip("*")

    def reading(value, word: str) -> readings.Reading:
        """A reading the browser sent back (ARPAbet), or espeak-ng's for None."""
        if value is None:
            return readings.espeak_reading(word, "en", run=RUN)
        if not isinstance(value, str):
            raise ApiError("phonemes must be text", 400)
        if len(value) > words.SOUNDS_LIMIT:  # what a save would refuse, and the cost of a round grows with it
            raise ApiError(TOO_LONG, 400)
        try:
            return readings.from_arpabet(value)
        except ValueError as e:
            raise ApiError(str(e), 400) from None

    async def body_of(request: Request) -> dict:
        body = await request.json()
        if not isinstance(body, dict):
            raise ApiError("Expected an object", 400)
        return body

    async def run(request: Request, fn):
        try:
            return await asyncio.to_thread(fn)
        except Unavailable:
            raise ApiError(NO_ESPEAK if person_of(request).id == OWNER_ID else NOT_SET_UP, 503) from None

    async def get_uses(request: Request):
        word, book = word_of(request)
        def found():
            picked, total = uses(book, word.rstrip("*"))
            return picked, total, choose_in(book, word, picked)  # a wildcard entry changes every ending
        picked, total, where = await asyncio.to_thread(found)
        return JSONResponse({"uses": [{"id": u.id, "chapter": u.chapter, "lead": u.lead, "before": u.before,
                                       "word": u.word, "after": u.after} for u in picked], "total": total,
                             "choose_in": where})  # the sentence the choices play in

    async def get_choices(request: Request):
        word = english(request)

        now = request.query_params.get("now")  # the way saved now (a pick by ear): never offered again as a choice

        def offered():
            written = readings.espeak_reading(word, "en", run=RUN)  # espeak-ng is needed: its reading, the rhymes
            if not _fits(written):
                raise ApiError(TOO_LONG, 409)  # before any clip: a pick by ear of it couldn't be saved
            # sounds a words file takes need not be a reading (no vowel: "Hmm = /HH M/"): then nothing is left out
            try:
                saved = readings.from_arpabet(now) if now and len(now) <= words.SOUNDS_LIMIT else None
            except ValueError:
                saved = None
            got = candidates.first_round(word, "en", run=RUN, n=4 if saved else 3)
            if saved is not None:
                got = [r for r in got if r.key() != saved.key() and candidates.label(r) != candidates.label(saved)]
            return [_choice(r) for r in got if _fits(r)][:3]  # whatever built it, only what a save would take
        return JSONResponse({"choices": await run(request, offered)})

    async def post_more(request: Request):
        word = english(request)
        body = await body_of(request)
        heard = body.get("heard", [])
        if not isinstance(heard, list) or len(heard) > HEARD_LIMIT:
            raise ApiError("heard must be a list", 400)

        def offered():
            pick = reading(body.get("pick"), word)
            were = [reading(h, word) for h in heard]
            return [_choice(r) for r in candidates.more_like(pick, {r.key() for r in were}, word=word, run=RUN,
                                                             shown={candidates.label(r) for r in were}) if _fits(r)]
        return JSONResponse({"choices": await run(request, offered)})

    async def post_chips(request: Request):
        word = english(request)
        body = await body_of(request)
        return JSONResponse(await run(request, lambda: readings.chips(reading(body.get("phonemes"), word), RUN)))

    async def post_build(request: Request):
        word = english(request)
        body = await body_of(request)
        stress, vowels, consonants = body.get("stress"), body.get("vowels") or {}, body.get("consonants") or {}
        if not (stress is None or isinstance(stress, int)) or not isinstance(vowels, dict) \
                or not isinstance(consonants, dict):
            raise ApiError("Unexpected chips", 400)

        def built():
            try:
                r = readings.build(reading(body.get("phonemes"), word), stress,
                                   {int(k): str(v) for k, v in vowels.items()},
                                   {str(k): str(v) for k, v in consonants.items()})
            except ValueError as e:
                raise ApiError(str(e), 400) from None
            if not _fits(r):
                raise ApiError(TOO_LONG, 400)
            return readings.chips(r, RUN)
        return JSONResponse(await run(request, built))

    at = "/api/v2/books/{book_id}/words/{word}"
    return [Route(f"{at}/uses", get_uses, methods=["GET"]),
            Route(f"{at}/choices", get_choices, methods=["GET"]),
            Route(f"{at}/more", post_more, methods=["POST"]),
            Route(f"{at}/chips", post_chips, methods=["POST"]),
            Route(f"{at}/build", post_build, methods=["POST"])]
