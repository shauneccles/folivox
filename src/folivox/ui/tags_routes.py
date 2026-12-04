"""The v2 routes of a book's expression tags: the chips of one chapter, rule suggestions, and a person's choices.

Owner decision (2026-12-01): a suggestion changes nothing until a person accepts it. A tag is kept in the book's markup
file, the one the classic editor and the automatic markup use; a book read by one voice reads the tags too
(``Markup.one_voice``). Hearing a tag goes through the clip lane (``POST /api/v2/clips`` with ``tone``), with and
without it.
"""
from __future__ import annotations

import asyncio
import math
import threading
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox import markup as mk
from folivox import tag_suggest as ts
from folivox.ui.allowance import money
from folivox.ui.ownership import require
from folivox.ui.sessions import person_of

CHANGED = "The book's text changed since these tags were made."
NOT_FOUND = "Not found"
ONLY_BOOK_OWNER = "Only the book's owner can ask the model for tags."
OVER_CAP = ("This chapter would cost about {usd}, and the markup spending cap has {left} left. Suggest tags still "
            "works, free, on this computer.")
NO_PRICE = "The price of this language model isn't known, so it can't be paid for from your allowance."
NO_SPEECH = "This chapter has no lines of speech for the model to read."
NO_MODEL = "The book's model can't be asked right now. Suggest tags still works, free, on this computer."
BUSY = "The language model is already working on this book."
NOT_FREE = "This reader only takes the tags in its list."
MAX_LINES = 8  # sentences Add a tag lists for a search
TAGS_SPEND = "tags:"  # a ledger entry's ``what`` for a model run's spend


def ceil_cent(usd: float) -> float:
    """``usd`` rounded up to the next cent: the spending cap of a run whose estimate was shown."""
    return math.ceil(round(usd * 100, 6)) / 100


_lock = threading.RLock()  # one change to a book's markup file at a time


def markup_file(state, book_id: str) -> Path:
    return state.data_dir / "markup" / f"{Path(book_id).name}.json"


def _saved(state, book_id: str) -> mk.Markup | None:
    f = markup_file(state, book_id)
    if not f.is_file():
        return None
    try:
        return mk.Markup.load(f)
    except (mk.MarkupError, OSError, ValueError):
        return None


def stale_by_split(state, book_id: str, book, depths=(1, 2, 3)) -> dict[str, int]:
    """For each split, how many marked chapters read now it would leave unread ({} with no markup)."""
    m = _saved(state, book_id)
    if m is None:
        return {}
    now = book.chapters(m.depth)
    return {str(d): len(mk.lost_at(m, now, book.chapters(d))) for d in depths}


def stale_names_by_split(state, book_id: str, book, depths=(1, 2, 3)) -> dict[str, list[str]]:
    """For each split, the names of the marked chapters read now it would leave unread ({} with no markup)."""
    m = _saved(state, book_id)
    if m is None:
        return {}
    now = book.chapters(m.depth)
    return {str(d): [m.chapters[i].title or f"Chapter {i + 1}" for i in mk.lost_at(m, now, book.chapters(d))]
            for d in depths}


def follow_split(state, book_id: str, depth: int) -> None:
    """The markup follows the book's split: its depth changes, and its chapters are fitted to the new split's (marks
    on text no chapter is now are kept by that text; going back finds them again, with nothing paid twice)."""
    f = markup_file(state, book_id)
    with _lock:
        if f.is_file():
            m = mk.Markup.load(f)
            if m.depth != depth:
                m.depth = depth
                mk.seat(m, state.book(book_id)["book"].chapters(depth))
                m.save(f)


def change_markup(state, book_id: str, fn) -> object:
    """``fn(markup)`` on the book's markup as it is now, saved after, one change at a time: what any other change made
    meanwhile stays. Returns what ``fn`` returned."""
    f = markup_file(state, book_id)
    with _lock:
        markup = _load(state, book_id)
        out = fn(markup)
        f.parent.mkdir(parents=True, exist_ok=True)
        markup.save(f)
    return out


def _load(state, book_id: str) -> mk.Markup:
    f = markup_file(state, book_id)
    if f.is_file():
        return mk.Markup.load(f)
    from folivox.ui import book_settings

    return mk.Markup(depth=book_settings.load(state.data_dir, book_id).depth)  # first marks: at the book's split


def _chapter(state, book_id: str, markup: mk.Markup, n: int, ApiError):
    chapters = state.book(book_id)["book"].chapters(markup.depth)
    if not 0 <= n < len(chapters):
        raise ApiError(NOT_FOUND, 404)
    cm = markup.chapters.get(n)
    stale = cm is not None and cm.sig and cm.sig != mk.chapter_sig(chapters[n])
    return chapters, chapters[n], stale


def _int(body: dict, key: str, ApiError) -> int:
    v = body.get(key)
    if isinstance(v, bool) or not isinstance(v, int):
        raise ApiError(f"{key} must be a number", 400)
    return v


def _place(body: dict, ch, ApiError) -> tuple[int, int, str]:
    b, at = _int(body, "b", ApiError), _int(body, "at", ApiError)
    tag = mk.norm_tag(str(body.get("tag") or ""))
    if not tag or len(tag) > mk.MAX_TAG_CHARS or any(c in tag for c in "[]<>|\n"):
        raise ApiError("Pick a tag", 400)
    if not (0 <= b < len(ch.blocks) and 0 <= at < len(ch.blocks[b].text)) or "\n" in ch.blocks[b].text:
        raise ApiError(NOT_FOUND, 404)
    return b, at, tag


def tone_of(state, book_id: str, tone: object, ApiError) -> tuple[str, int, str, bool]:
    """A clip's ``tone`` ({chapter, b, at, tag, with}) as the sentence around the place, the place in it, the tag and
    whether it is said with the tag."""
    if not isinstance(tone, dict):
        raise ApiError("tone must be an object", 400)
    markup = _load(state, book_id)
    _, ch, _ = _chapter(state, book_id, markup, _int(tone, "chapter", ApiError), ApiError)
    b, at, tag = _place(tone, ch, ApiError)
    text = ch.blocks[b].text
    a, e = ts.sentence_of(text, at)
    return text[a:e].strip(), at - a - (len(text[a:e]) - len(text[a:e].lstrip())), tag, bool(tone.get("with", True))


def routes(ApiError, state, services: dict | None = None) -> list[Route]:
    services = services or {}
    def item(n: int, ch, d: dict, state_name: str, engine: str) -> dict:
        from folivox.tts import tags

        text = ch.blocks[d["b"]].text
        a, e = ts.sentence_of(text, d["at"])
        word = text[d["at"]:].split(maxsplit=1)[0].strip(".,;:!?\"“”‘’()") if text[d["at"]:].strip() else ""
        given = tags.render(engine, d["tag"]) if engine else ""
        # CosyVoice 3 reads laughter, a sigh or a breath as its own sound token: the row says so
        own_sound = given[1:-1] if engine == "cosyvoice3" and given.startswith("[") else None
        return {"chapter": n, "b": d["b"], "at": d["at"], "tag": d["tag"], "state": state_name, "by": d.get("by", ""),
                "why": d.get("why", ""), "before": text[a:d["at"]].lstrip(), "after": text[d["at"]:e].rstrip(),
                "word": word, "used_here": bool(given) if engine else True, "own_sound": own_sound}

    def typed_items(n: int, ch, engine: str, tags_on: bool) -> list[dict]:
        """The directions typed into the chapter's own text ("[whispering]"): read by the same rule as a tag, so the
        list says which the reader acts on, in what spelling, and which it leaves out and why (2026-12-04): "reader"
        (no tag for it), "poem" (a stanza takes no tags) or "off" (the book's tags are turned off), as the render
        does (text/chunk.py)."""
        from folivox.book import BlockKind
        from folivox.text.brackets import directions, pair_tags, paired
        from folivox.tts import tags

        out = []
        for b, block in enumerate(ch.blocks):
            text = block.text
            pairs = paired(text)
            cuts = pair_tags(pairs)

            def shown(a: int, e: int, text=text, cuts=cuts) -> str:  # text[a:e] as read: no paired tags in it
                out, at = [], a
                for x, y in cuts:
                    if x < e and y > at:
                        out.append(text[at:max(at, x)])
                        at = max(at, y)
                return "".join(out) + text[at:e] if at < e else "".join(out)

            for p in pairs:  # "<whisper>Gently now</whisper>": Drama 3 gets the tags, the others read the words only
                a, e = ts.sentence_of(text, p.start)
                words = shown(p.inner, p.close).strip()
                given = tags.render(engine, p.tag) if engine else ""
                left_out = ("poem" if block.kind == BlockKind.POEM else "off" if not tags_on
                            else "reader" if engine and not given else None)
                out.append({"chapter": n, "b": b, "at": p.start, "tag": p.tag, "state": "typed", "by": "", "why": "",
                            "before": shown(a, p.start).strip(), "after": shown(p.inner, e).strip(),
                            "word": words.split(maxsplit=1)[0].strip(".,;:!?\"“”‘’()") if words else "",
                            "used_here": left_out is None, "left_out": left_out, "given": None, "own_sound": None,
                            "paired": True})
            for d in directions(text):
                a, e = ts.sentence_of(text, d.start)
                rest = text[d.end:e].strip()
                word = rest.split(maxsplit=1)[0].strip(".,;:!?\"“”‘’()") if rest else ""
                given = tags.render(engine, d.tag) if engine else ""
                spelled = given[1:-1] if given.startswith("[") else ""
                left_out = ("poem" if block.kind == BlockKind.POEM else "off" if not tags_on
                            else "reader" if engine and not given else None)
                out.append({"chapter": n, "b": b, "at": d.start, "tag": d.tag, "state": "typed", "by": "", "why": "",
                            "before": text[a:d.start].strip(), "after": rest, "word": word,
                            "used_here": left_out is None, "left_out": left_out,
                            "given": spelled if spelled and spelled != d.tag and not left_out else None,
                            "own_sound": None})
        return out

    async def get_tags(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        try:
            n = int(request.query_params.get("chapter", "0"))
        except ValueError:
            raise ApiError("chapter must be a number", 400) from None
        engine = request.query_params.get("engine", "")

        def read() -> dict:
            markup = _load(state, bid)
            chapters, ch, stale = _chapter(state, bid, markup, n, ApiError)
            cm = markup.chapters.get(n)
            items = [] if stale or cm is None else (
                [item(n, ch, {"b": m.block, "at": m.at, "tag": m.tag}, "used", engine) for m in cm.marks
                 if m.block < len(ch.blocks) and m.at < len(ch.blocks[m.block].text)]
                + [item(n, ch, d, "suggested", engine) for d in cm.suggestions])
            items += typed_items(n, ch, engine, markup.expression_tags)  # the book's own text: never stale
            items.sort(key=lambda x: (x["b"], x["at"]))
            owner = state.owners.owner_of("book", bid)
            known = state.people.get(owner)
            return {"chapter": n, "chapters": len(chapters), "title": ch.title, "stale": bool(stale), "items": items,
                    "person": {"id": owner, "name": known.name if known else owner}}  # whose book: the model button's

        return JSONResponse(await asyncio.to_thread(read))

    def changing(fn):
        async def handler(request: Request):
            bid = request.path_params["book_id"]
            require(request, "book", bid)
            body = await request.json()
            if not isinstance(body, dict):
                raise ApiError("The request body must be a JSON object", 400)

            def run():
                with _lock:
                    markup = _load(state, bid)
                    chapters, ch, stale = _chapter(state, bid, markup, _int(body, "chapter", ApiError), ApiError)
                    if stale:
                        raise ApiError(CHANGED, 409)
                    out = fn(markup, ch, body, state.book(bid)["book"].lang)
                    mk.stamp(markup, chapters)
                    f = markup_file(state, bid)
                    f.parent.mkdir(parents=True, exist_ok=True)
                    markup.save(f)
                    return out

            return JSONResponse(await asyncio.to_thread(run))
        return handler

    def suggest(markup, ch, body, lang):
        n = body["chapter"]
        found = [ts.Suggestion(n, s.block, s.at, s.tag, s.by, s.why) for s in ts.by_rules([ch], lang)]
        texts = {(n, s.block): ch.blocks[s.block].text for s in found}
        return {"added": ts.add(markup, found, texts)}

    def accept(markup, ch, body, _lang):
        b, at, tag = _place(body, ch, ApiError)
        if not ts.accept(markup, body["chapter"], b, at, tag):
            raise ApiError(NOT_FOUND, 404)
        return {"ok": True}

    def dismiss(markup, ch, body, _lang):
        b, at, tag = _place(body, ch, ApiError)
        if not ts.dismiss(markup, body["chapter"], b, at, tag):
            raise ApiError(NOT_FOUND, 404)
        return {"ok": True}

    def add(markup, ch, body, _lang):
        from folivox.tts import tags

        b, at, tag = _place(body, ch, ApiError)
        engine = body.get("engine")
        if engine is not None and not tags.takes(str(engine), tag):  # free words on Fish S2 and Fish online only
            raise ApiError(NOT_FREE, 400)
        markup.add_mark(body["chapter"], b, at, tag)
        return {"ok": True}

    def remove(markup, ch, body, _lang):
        b, at, tag = _place(body, ch, ApiError)
        cm = markup.chapter(body["chapter"])
        mark = mk.Mark(b, at, tag)
        if mark not in cm.marks:
            raise ApiError(NOT_FOUND, 404)
        cm.marks.remove(mark)
        return {"ok": True}


    # ---- Add a tag: each reader's list, and finding a line (Wave 2) -------------------------------------------------

    async def vocabulary(request: Request):
        from folivox.tts import tags

        return JSONResponse(tags.vocabulary(request.query_params.get("engine", "")))

    async def lines(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        n = chapter_q(request)
        wanted = [w for w in (x.strip(".,;:!?\"“”‘’()").lower() for x in request.query_params.get("q", "").split())
                  if len(w) >= 2]

        def find() -> dict:
            import re

            markup = _load(state, bid)
            _, ch, _ = _chapter(state, bid, markup, n, ApiError)
            out: list[dict] = []
            if not wanted:
                return {"lines": out}
            for b, block in enumerate(ch.blocks):
                text = block.text
                if "\n" in text:
                    continue
                at = 0
                while at < len(text) and len(out) < MAX_LINES:
                    a, e = ts.sentence_of(text, at)
                    e = min(e, len(text))
                    sentence = text[a:e]
                    if all(w in sentence.lower() for w in wanted):
                        lead = len(sentence) - len(sentence.lstrip())
                        out.append({"b": b, "start": a + lead, "text": sentence.strip(),
                                    "words": [{"at": a + m.start(), "word": m.group(0)}
                                              for m in re.finditer(r"\w[\w'’-]*", sentence)]})
                    at = e if e > at else at + 1
                if len(out) >= MAX_LINES:
                    break
            return {"lines": out}

        return JSONResponse(await asyncio.to_thread(find))

    # ---- the book's markup model, for the book's owner (Wave 2, owner decision Q4) ---------------------------------

    def own(request: Request) -> tuple[str, object]:
        """The book and the person asking, who must be the book's owner: 404 for a book they can't see, 403 for the
        studio's owner on a guest's book (only a book's owner sends its text to a model)."""
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        person = person_of(request)
        if state.owners.owner_of("book", bid) != person.id:
            raise ApiError(ONLY_BOOK_OWNER, 403)
        return bid, person

    def model_of():
        """(llm, provider, model, label, price) of the book's markup model, as the markup editor asks it."""
        from folivox import config
        from folivox import markup_cost as mc
        from folivox import markup_llm as ml
        from folivox.llm import LLMS

        provider = config.provider("llm") or LLMS.default
        model = mc.default_model(provider)
        if "llm" in services:
            llm = services["llm"](None)
        else:
            llm, model = ml.make_llm(None, model or None)
        price = mc.price_of(provider, model)
        return llm, provider, model, mc.model_label(model) or provider, price

    def plan_of(bid: str, n: int, person) -> dict:
        """What one model run over chapter ``n`` would cost, and why it can't run (None: it can)."""
        from folivox import markup_cost as mc
        from folivox.llm import LLMS

        markup = _load(state, bid)
        chapters, _, _ = _chapter(state, bid, markup, n, ApiError)
        why, llm, label, price, model = None, None, "", None, ""
        try:
            from folivox import config

            provider = config.provider("llm") or LLMS.default
            label = mc.model_label(mc.default_model(provider)) or provider
            llm, provider, model, label, price = model_of()
        except Exception as e:  # noqa: BLE001 — a missing key, an unknown provider, a bad price in config.toml
            from folivox import diag

            diag.event("the book's markup model can't be asked", level=30, error=str(e))
            why = NO_MODEL  # plain words: the error itself is in the log (review M7)
        usd = ts.model_estimate(chapters, state.book(bid)["book"].lang, price, {n})
        left = state.ledger.left(person)
        if why is None and usd is not None and usd == 0 and not (price and price.free):
            why = NO_SPEECH
        if why is None and usd is None and left is not None:
            why = NO_PRICE
        return {"label": label, "usd": None if usd is None else round(usd, 4), "left": left, "why": why,
                "llm": llm, "model": model, "price": price, "depth": markup.depth}

    def chapter_q(request: Request) -> int:
        try:
            return int(request.query_params.get("chapter", "0"))
        except ValueError:
            raise ApiError("chapter must be a number", 400) from None

    async def model_get(request: Request):
        bid, person = own(request)
        p = await asyncio.to_thread(plan_of, bid, chapter_q(request), person)
        # a guest sees no model's name outside Details (review, batch 1 re-check): the page says "the book's model"
        label = p["label"] if person.role == "owner" else None
        return JSONResponse({"label": label, **{k: p[k] for k in ("usd", "left", "why")}})

    async def model_start(request: Request):
        from folivox import markup_cost as mc
        from folivox.ui import markup_routes

        bid, person = own(request)
        body = await request.json()
        if not isinstance(body, dict):
            raise ApiError("The request body must be a JSON object", 400)
        n = _int(body, "chapter", ApiError)
        p = await asyncio.to_thread(plan_of, bid, n, person)
        if p["why"]:
            raise ApiError(p["why"], 409)
        usd, left = p["usd"], p["left"]
        cap = ceil_cent(usd) if usd else None
        if left is not None and usd is not None and cap is not None and cap > left + 1e-9:
            return JSONResponse({"problems": [{"code": "over_cap", "message": OVER_CAP.format(
                usd=money(usd), left=money(left, up=False))}]}, status_code=422)
        t = state.markup_tasks.get(bid)
        if t is not None and t.state == "running":
            raise ApiError(BUSY, 409)
        rid = None
        if left is not None and cap:  # a guest's spend comes from their allowance, as a paid clip's does
            from folivox.ui.allowance import OverAllowance

            try:
                rid = state.ledger.reserve(person, cap, f"{TAGS_SPEND}{bid}")
            except OverAllowance as e:
                return JSONResponse({"problems": [{"code": "over_cap", "message": OVER_CAP.format(
                    usd=money(usd), left=money(e.left, up=False))}]}, status_code=422)
        budget = mc.Budget(p["price"], cap, hint="the chapter's estimate was reached")

        def settle(task) -> None:
            if rid is None:
                return
            spent = budget.usd or 0.0
            if spent > 0:
                state.ledger.settle(rid, min(spent, cap))
            else:
                state.ledger.release(rid)

        try:
            markup_routes.run_tags(state, bid, {n}, p["llm"], p["model"], budget, depth=p["depth"], on_end=settle)
        except markup_routes.Busy:
            if rid is not None:
                state.ledger.release(rid)
            raise ApiError(BUSY, 409) from None
        except BaseException:  # it never started: nothing is held for it (review M12)
            if rid is not None:
                state.ledger.release(rid)
            raise
        return JSONResponse({"state": "running"}, status_code=202)

    async def model_state(request: Request):
        bid, _ = own(request)
        t = state.markup_tasks.get(bid)
        if t is None or t.task != "tags":
            return JSONResponse({"state": "idle", "message": "", "stats": {}})
        snap = t.snapshot()
        return JSONResponse({k: snap[k] for k in ("state", "message", "stats", "reason")})

    async def model_cancel(request: Request):
        bid, _ = own(request)
        t = state.markup_tasks.get(bid)
        if t is not None and t.task == "tags":
            t.cancel.set()
        return JSONResponse({"ok": True})

    return [Route("/api/v2/books/{book_id}/tags", get_tags),
            Route("/api/v2/tags/vocabulary", vocabulary),
            Route("/api/v2/books/{book_id}/tags/lines", lines),
            Route("/api/v2/books/{book_id}/tags/model", model_get),
            Route("/api/v2/books/{book_id}/tags/model", model_start, methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/model/state", model_state),
            Route("/api/v2/books/{book_id}/tags/model/cancel", model_cancel, methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/suggest", changing(suggest), methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/accept", changing(accept), methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/dismiss", changing(dismiss), methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/add", changing(add), methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/remove", changing(remove), methods=["POST"])]
