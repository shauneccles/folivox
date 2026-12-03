"""The seam between the classic studio handlers and the routes built on top of them.

A person-scoped route checks who owns a book, then calls a classic handler (or one of the helpers here) instead of
re-implementing it: `state.core.handlers["get_meta"](request)` runs the same code as `GET /api/books/{book_id}/meta`.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from starlette.requests import Request
from starlette.responses import Response

from folivox.pipeline import RenderOptions
from folivox.ui.gen import GenJob
from folivox.ui.jobs import Job
from folivox.voices import VoiceEntry


@dataclass
class StudioCore:
    handlers: dict[str, Callable[[Request], Awaitable[Response]]]  # every classic handler, by function name
    build_options: Callable[[dict, dict, str], RenderOptions]
    store_book: Callable[[bytes, str, str], dict]  # (data, filename, salt) -> book summary
    store_text: Callable[[str, str, str], dict]  # (title, text, salt) -> book summary
    library_read: Callable[[], dict]
    language_use: Callable[[str, int], dict]  # (book_id, depth) -> {"shares", "used": {speaker: {lang: letters}}, ...}
    # (upload, voice id, *, name, gender, lang, transcript, engine) -> (the voice, warnings about the sample)
    save_voice: Callable[..., Awaitable[tuple[VoiceEntry, list[str]]]]
    gen_params: Callable[[dict], dict]  # a generation's body, checked as /api/gen/start checks it
    gen_cost: Callable[[dict], dict]  # checked params -> {"chars", "usd" (None: no published price), "note"}
    # (checked params, book_id, plain: error -> what the job says instead); RuntimeError while another job runs
    gen_launch: Callable[..., GenJob]
    gen_keep: Callable[..., VoiceEntry]  # (job, take name, voice id, *, name, gender, lang), blocking
    cover_kind: Callable[[str], str]  # book_id -> custom | none | book | "" (reads the book)
    saved_details: Callable[[str], dict]  # book_id -> the details saved for it, {} when none (reads no book)
    on_done: list[Callable[[Job], None]] = field(default_factory=list)  # run after the library's own recorder
