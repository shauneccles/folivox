"""The v2 routes of a book's expression tags: the chips of one chapter, rule suggestions, and a person's choices.

Owner decision (2026-12-01): a suggestion changes nothing until a person accepts it. A tag is kept in the book's markup
file, the one the classic editor and the automatic markup use; a book read by one voice reads the tags too
(``Markup.one_voice``). Hearing a tag goes through the clip lane (``POST /api/v2/clips`` with ``tone``), with and
without it.
"""
from __future__ import annotations

import asyncio
import threading
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox import markup as mk
from folivox import tag_suggest as ts
from folivox.ui.ownership import require

CHANGED = "The book's text changed since these tags were made."
NOT_FOUND = "Not found"
_lock = threading.RLock()  # one change to a book's markup file at a time


def markup_file(state, book_id: str) -> Path:
    return state.data_dir / "markup" / f"{Path(book_id).name}.json"


def _load(state, book_id: str) -> mk.Markup:
    f = markup_file(state, book_id)
    return mk.Markup.load(f) if f.is_file() else mk.Markup()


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


def routes(ApiError, state) -> list[Route]:
    def item(n: int, ch, d: dict, state_name: str, engine: str) -> dict:
        from folivox.tts import tags

        text = ch.blocks[d["b"]].text
        a, e = ts.sentence_of(text, d["at"])
        word = text[d["at"]:].split(maxsplit=1)[0].strip(".,;:!?\"“”‘’()") if text[d["at"]:].strip() else ""
        return {"chapter": n, "b": d["b"], "at": d["at"], "tag": d["tag"], "state": state_name, "by": d.get("by", ""),
                "why": d.get("why", ""), "before": text[a:d["at"]].lstrip(), "after": text[d["at"]:e].rstrip(),
                "word": word, "used_here": bool(tags.render(engine, d["tag"])) if engine else True}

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
            items.sort(key=lambda x: (x["b"], x["at"]))
            return {"chapter": n, "chapters": len(chapters), "title": ch.title, "stale": bool(stale), "items": items}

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
        b, at, tag = _place(body, ch, ApiError)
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

    return [Route("/api/v2/books/{book_id}/tags", get_tags),
            Route("/api/v2/books/{book_id}/tags/suggest", changing(suggest), methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/accept", changing(accept), methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/dismiss", changing(dismiss), methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/add", changing(add), methods=["POST"]),
            Route("/api/v2/books/{book_id}/tags/remove", changing(remove), methods=["POST"])]
