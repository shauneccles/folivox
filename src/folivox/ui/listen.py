"""Places to listen to after a render (Wave 2, owner decisions Q1 and Q2).

A place is a part of a finished render the studio is unsure of: one where the name check (folivox.qa.phonemes) heard a
listed word otherwise than its respelling, a warning only, or one whose kept take still failed the word check after
every retake. Each is played from its own take in the journal (Q1: a sample, never a book player). "Sounds right" is
remembered per book, part and word in <data>/listen/<book>.json, so a re-make does not ask again. "Make this part
again" forgets that take, moves its seed on (journal meta ``retake_<key>``, read by pipeline.retake_base) and queues
the render again with the same plan, tied to its entry (``remake_of``) so its row stays one row.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from dataclasses import asdict
from pathlib import Path

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from folivox.journal import Journal
from folivox.ui import words
from folivox.ui.ownership import require
from folivox.ui.people import OWNER_ID
from folivox.ui.sessions import person_of

KEY = re.compile(r"^[0-9a-f]{16,64}$")
_lock = threading.Lock()


def ok_file(data_dir: Path, book_id: str) -> Path:
    return Path(data_dir) / "listen" / f"{Path(book_id).name}.json"


def ok_of(data_dir: Path, book_id: str) -> set[tuple[str, str]]:
    """The (part key, word) pairs someone said sound right."""
    try:
        d = json.loads(ok_file(data_dir, book_id).read_text(encoding="utf-8"))
        return {(str(k), str(w).lower()) for k, w in d.get("ok", [])}
    except (OSError, ValueError, TypeError, AttributeError):
        return set()


def mark_ok(data_dir: Path, book_id: str, key: str, word: str) -> None:
    with _lock:
        ok = ok_of(data_dir, book_id) | {(key, word.lower())}
        f = ok_file(data_dir, book_id)
        f.parent.mkdir(parents=True, exist_ok=True)
        part = f.with_suffix(".json.part")
        part.write_text(json.dumps({"ok": sorted(ok)}, ensure_ascii=False), encoding="utf-8")
        os.replace(part, f)


def _split(source: str, word: str) -> tuple[str, str, str] | None:
    """The sentence of ``source`` around the first whole ``word`` in it, as (before, word as written, after)."""
    from folivox.tag_suggest import sentence_of

    m = re.search(rf"(?<!\w){re.escape(word)}(?!\w)", source, re.I) if word else None
    if m is None:
        return None
    a, e = sentence_of(source, m.start())
    return source[a:m.start()].lstrip(), m.group(0), source[m.end():e].rstrip()


def places_of(journal: Journal | None, ok: set[tuple[str, str]]) -> list[dict]:
    """A render's places to listen to, in reading order, less those in ``ok`` ((key, word) said to sound right).

    Each is ``{kind: "name" | "word", key, chapter (from 1), minute, before, word, after, say, heard, book_word, tries,
    gone, parts}``. ``parts``: how many parts of the render read the word; ``minute``: the kept takes' length
    before the part in its chapter; for a word place, ``heard`` and ``book_word`` are the first word the check found
    wrong; ``gone``: the take's file was cleaned away."""
    from folivox.qa import words as qa_words

    if journal is None:
        return []
    chunks = journal.chunks()
    at = {c.key: c for c in chunks}
    takes = {c.key: journal.take(c.key) for c in chunks}
    minutes: dict[str, int] = {}
    seconds: dict[int, float] = {}
    for c in chunks:
        minutes.setdefault(c.key, round(seconds.get(c.chapter, 0.0) / 60))
        t = takes.get(c.key)
        seconds[c.chapter] = seconds.get(c.chapter, 0.0) + (t.duration if t else 0.0)
    lang = journal.meta("lang") or "en"
    found: list[tuple[tuple, dict]] = []

    def place(kind: str, key: str, word: str, say: str, heard: str | None, book_word: str | None) -> None:
        c, t = at[key], takes.get(key)
        if (key, word.lower()) in ok:
            return
        split = _split(c.source, word)
        before, written, after = split if split else ("", "", c.source)
        has = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.I) if word else None
        parts = len({x.key for x in chunks if has.search(x.source)}) if has is not None else 0
        found.append(((c.chapter, c.idx, len(before)), {
            "kind": kind, "key": key, "chapter": c.chapter + 1, "minute": minutes.get(key, 0), "before": before,
            "word": written or word, "after": after, "say": say, "heard": heard, "book_word": book_word,
            "tries": t.takes if t else 0, "gone": not journal.is_done(key), "parts": parts,
            "score": t.score if t else None}))

    for f in journal.word_flags(gone=True):
        place("name", f["key"], f["word"], f["say"], None, None)
    for c, t in journal.flagged():
        report = qa_words.check(c.source, t.asr or "", lang)
        book_word, heard = report.errors[0] if report.errors else ("", "")
        first = book_word.split()[0] if book_word else ""
        place("word", c.key, first, "", heard or None, book_word or None)
    return [p for _, p in sorted(found, key=lambda x: x[0])]


def journal_of(work_dir: str | Path | None) -> Journal | None:
    """The render's journal, or None when its folder (or the journal in it) is gone: opening one never makes one."""
    if not work_dir or not (Path(work_dir) / "journal.sqlite").is_file():
        return None
    return Journal(Path(work_dir))


def work_dir_of(state, entry) -> str | None:
    """Where a render keeps its takes: recorded on its entry as it ended, or its running job's."""
    if entry.payload.get("work_dir"):
        return entry.payload["work_dir"]
    job = state.manager.jobs.get(entry.job_id) if entry.job_id else None
    return str(job.opts.resolved_work_dir()) if job is not None and job.opts is not None else None


def listed(state, entry) -> list[dict]:
    j = journal_of(work_dir_of(state, entry))
    try:
        return places_of(j, ok_of(state.data_dir, entry.book_id))
    finally:
        if j is not None:
            j.close()


_counts: dict[str, tuple[tuple, int]] = {}  # work dir -> (the journal's and the list's stamps, places)


def count(state, entry) -> int:
    """How many places a render has to listen to (so far, while it runs); 0 for another kind. Read again only when
    its journal or the book's Sounds right list changed."""
    if entry.kind != "render" or entry.state not in ("done", "running"):
        return 0
    work = work_dir_of(state, entry)
    if not work:
        return 0
    stamp = []
    for f in (Path(work) / "journal.sqlite", Path(work) / "journal.sqlite-wal", ok_file(state.data_dir, entry.book_id)):
        try:
            s = f.stat()
            stamp.append((s.st_mtime_ns, s.st_size))
        except OSError:
            stamp.append(None)
    key = tuple(stamp)
    hit = _counts.get(work)
    if hit is not None and hit[0] == key:
        return hit[1]
    try:
        n = len(listed(state, entry))
    except Exception:  # noqa: BLE001 — a journal being written or damaged: no count rather than a broken list
        return 0
    _counts[work] = (key, n)
    return n


def details(p: dict, threshold) -> str:
    """The owner's line about a place: what was heard, the level and the takes (never shown to a guest)."""
    tries = f"{p['tries']} take{'s' if p['tries'] != 1 else ''}"
    if p["kind"] == "name":
        return f"name check · said as {p['say']} · score {p['score'] if p['score'] is not None else '?'} · {tries}"
    return f"heard: “{p['heard'] or '?'}” · word check, threshold {threshold} · {tries}, best kept"


ONLY_BOOK_OWNER = "Only the book's owner can make its parts again."
# no reader's name and no price: the page words the ask from `usd` and `engine` (review I1, I7)
PAID_RETAKE = "Making this part again is paid from your allowance. Agree to its price first."

def routes(ApiError, state) -> list[Route]:
    def entry_of(request: Request):
        eid = request.path_params["entry_id"]
        require(request, "job", eid)
        entry = state.queue.get(eid)
        if entry is None or entry.kind != "render":
            raise ApiError("Not found", 404)
        return entry

    def key_of(request: Request) -> str:
        key = request.path_params["key"]
        if not KEY.match(key):
            raise ApiError("Not found", 404)
        return key

    async def get_places(request: Request):
        entry = entry_of(request)
        owner = person_of(request).id == OWNER_ID

        def read() -> dict:
            j = journal_of(work_dir_of(state, entry))
            try:
                found = places_of(j, ok_of(state.data_dir, entry.book_id))
                threshold = j.meta("qa_threshold") if j is not None else None
            finally:
                if j is not None:
                    j.close()
            out = [{k: v for k, v in p.items() if k != "score"} for p in found]
            owner_pid = state.owners.owner_of("book", entry.book_id)
            for p in out:  # the sheet's box starts from what is saved for the word, in the list it is saved in
                if p["kind"] == "name":
                    p["stored"], p["stored_plain"], p["from"] = words.saved_as(state.data_dir, entry.book_id,
                                                                               owner_pid, p["word"])
            return {"places": out, "owner_details": [details(p, threshold) for p in found] if owner else None}

        return JSONResponse(await asyncio.to_thread(read))

    async def audio(request: Request):
        entry = entry_of(request)
        key = key_of(request)
        work = work_dir_of(state, entry)
        path = Path(work) / "audio" / f"{key}.flac" if work else None
        if path is None or not path.is_file() or path.stat().st_size == 0:
            raise ApiError("Not found", 404)
        return FileResponse(path, media_type="audio/flac", headers={"Cache-Control": "private, max-age=86400"})

    async def sounds_right(request: Request):
        entry = entry_of(request)
        key = key_of(request)
        body = await request.json()
        word = body.get("word") if isinstance(body, dict) else None
        if not isinstance(word, str) or not word.strip():
            raise ApiError("word must be text", 400)
        await asyncio.to_thread(mark_ok, state.data_dir, entry.book_id, key, word.strip())
        return JSONResponse({"ok": True})

    async def retake(request: Request):
        from folivox.ui import remake
        from folivox.ui.allowance import OverAllowance
        from folivox.ui.capabilities import engine_caps

        entry = entry_of(request)
        body = await request.json()
        keys = body.get("keys") if isinstance(body, dict) else None
        if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and KEY.match(k) for k in keys):
            raise ApiError("Not found", 404)
        if entry.pid != person_of(request).id:  # the book's owner decides (review I2); the studio owner can only look
            raise ApiError(ONLY_BOOK_OWNER, 403)
        if entry.state in ("waiting", "running"):
            raise ApiError("This book is still being made.", 409)
        from folivox.ui import preflight

        refused = preflight.licence_gate(state.people.get(entry.pid), entry.payload["engine"])
        if refused is not None:  # checked before any take is forgotten: the book stays as it is
            return JSONResponse({"problems": [asdict(refused)]}, status_code=422)
        caps = engine_caps(entry.payload["engine"])
        usd = None
        if caps.paid:  # every part made again on a paid reader shows its price and asks first (review I1)
            usd = await asyncio.to_thread(remake.paid, state, entry.id, keys)
            if body.get("confirm_cost") is not True:
                return JSONResponse({"problems": [{"code": "confirm_cost", "message": PAID_RETAKE, "blocking": True,
                                                   "fix": None}], "usd": usd, "engine": caps.name}, status_code=422)

        def forget() -> int:
            j = journal_of(work_dir_of(state, entry))
            if j is None:
                raise ApiError("Not found", 404)
            try:
                planned = {c.key for c in j.chunks()}
                if not set(keys) <= planned:
                    raise ApiError("Not found", 404)
                for key in keys:
                    t = j.take(key)
                    j.set_meta(**{f"retake_{key}": int(j.meta(f"retake_{key}", 0) or 0) + (t.takes if t else 1)})
                    j.db.execute("DELETE FROM takes WHERE key = ?", (key,))
                    j.db.execute("DELETE FROM word_flags WHERE key = ?", (key,))
                    j.audio_path(key).unlink(missing_ok=True)
                return len(keys)
            finally:
                j.close()

        def start():
            # the gate again, before a take is forgotten: a start held for a running re-make runs later
            preflight.require_licence(state.people.get(entry.pid), entry.payload["engine"])
            preflight.require_cast(state, state.people.get(entry.pid), entry.book_id, entry.payload)
            n = forget()
            return state.requeue(entry, {"remake_of": entry.id, "remake": {"word": "", "say": "", "parts": n},
                                         "retake_keys": list(keys)}, usd=usd or 0.0, paid=caps.paid)

        guest = person_of(request).id != OWNER_ID
        made: list = []
        try:
            # a re-make of this book running already chose its parts: this one waits for it to end (review C1)
            note = {"word": "", "voice": None, "keys": list(keys)}
            now = await asyncio.to_thread(state.when_free, entry.id, lambda: made.append(start()), note)
        except OverAllowance as e:
            return JSONResponse({"problems": [asdict(preflight.over_allowance(usd or 0.0, e.left))]}, status_code=422)
        except preflight.LicenceRefused as e:
            return JSONResponse({"problems": [asdict(e.problem)]}, status_code=422)
        if not now:
            return JSONResponse({**state.job_item(entry, guest), "after_remake": True}, status_code=202)
        return JSONResponse({**state.job_item(made[0], guest), "after_remake": False}, status_code=202)

    return [Route("/api/v2/jobs/{entry_id}/listen", get_places),
            Route("/api/v2/jobs/{entry_id}/listen/{key}/audio", audio),
            Route("/api/v2/jobs/{entry_id}/listen/{key}", sounds_right, methods=["POST"]),
            Route("/api/v2/jobs/{entry_id}/retake", retake, methods=["POST"])]
