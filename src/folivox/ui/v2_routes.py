"""The people-aware API: /api/v2/..., each route checks who owns the book, job or voice, then calls the classic
handler. The routes live by subject in folivox.ui.v2 (people, books, jobs, voices; review I8); here are the helpers they
share and the table that puts them together, in the order Starlette matches them."""
from __future__ import annotations

from types import SimpleNamespace

from starlette.requests import Request
from starlette.routing import Route

from folivox import diag
from folivox.providers import ProviderError
from folivox.tts import ENGINES
from folivox.ui import book_settings, preflight, voice_checks
from folivox.ui.capabilities import (
    EngineCaps,
    engine_caps,
)
from folivox.ui.ownership import require
from folivox.ui.people import OWNER_ID, Person
from folivox.ui.sessions import person_of
from folivox.ui.v2 import books as v2_books
from folivox.ui.v2 import cast as v2_cast
from folivox.ui.v2 import jobs as v2_jobs
from folivox.ui.v2 import people as v2_people
from folivox.ui.v2 import voices as v2_voices
from folivox.ui.v2.common import (  # noqa: F401 — words_routes and the tests name these from here
    BOOK_HANDLERS,
    NOT_READY,
    OWNERS_ONLY,
    slug,
    voice_id,
)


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

    def summary_of(book_id: str, base: dict) -> dict:
        """A book as v2 answers it: ``base`` (its library entry or summary) with whose it is, its saved split,
        language and voices, and the title and author a person gave it over the book's own."""
        saved = book_settings.load(state.data_dir, book_id)
        details = state.core.saved_details(book_id)
        out = {"book_id": book_id, **{k: v for k, v in base.items() if k != "output"}, "depth": saved.depth,
               "voices": saved.voices, "stress": saved.stress,
               "engine": saved.engine, "voice": saved.voice, "speed": saved.speed,
               "person": named(state.owners.owner_of("book", book_id))}
        if saved.lang:
            out["lang"] = saved.lang
        for k in ("title", "author"):
            if details.get(k):
                out[k] = details[k]
        return out

    def listed(book_id: str, info: dict) -> dict:
        return summary_of(book_id, info)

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

    def owners(fn):
        async def handler(request: Request):
            if person_of(request).id != OWNER_ID:
                raise ApiError(OWNERS_ONLY, 403)
            return await fn(request)
        return handler

    async def json_object(request: Request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise ApiError("The request body must be a JSON object")
        return body

    def delegate(name: str):
        async def handler(request: Request):
            require(request, "book", request.path_params["book_id"])
            return await state.core.handlers[name](request)
        return handler

    v2 = SimpleNamespace(ApiError=ApiError, state=state, for_guest=for_guest, salt_of=salt_of, named=named,
                         listed=listed, summary_of=summary_of, reader_states=reader_states, owners=owners,
                         json_object=json_object)
    jobs = v2_jobs.build(v2)  # first: the queue's hooks, and what the others use of a job
    vars(v2).update({k: v for k, v in vars(jobs).items() if k != "routes"})
    people, books, voices = v2_people.build(v2), v2_books.build(v2), v2_voices.build(v2)
    cast = v2_cast.build(v2)
    # voice_checks' routes go before /voices/{voice_id}
    out = [*voice_checks.routes(ApiError, state, submit=jobs.submit, voice_item=voices.voice_item),
           *people.routes, *books.routes, *jobs.routes, *voices.routes, *cast.routes]
    for suffix, method, name in BOOK_HANDLERS:
        out.append(Route(f"/api/v2/books/{{book_id}}{suffix}", delegate(name), methods=[method]))
    return out
