"""The routes of the "Words to check" section: the list a book needs, one word's saying, and a word's clip.

A clip is made by the lane (cliplane.py); these routes hold what the lane does not know: whose clip it is, how many a
guest has made lately, and the money a paid clip takes from the allowance (held when it is asked for, settled at what
it cost when it ends, given back when it ends otherwise).
"""
from __future__ import annotations

import asyncio
import math
import re
import threading
import time
from dataclasses import asdict
from pathlib import Path

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from folivox.providers import ProviderError
from folivox.text.uses import SAY_IT, say_it, use_by_id
from folivox.ui import cliplane, preflight, tags_routes, v2_routes, words
from folivox.ui.allowance import OverAllowance
from folivox.ui.capabilities import engine_caps
from folivox.ui.ownership import require
from folivox.ui.people import OWNER_ID, Person
from folivox.ui.sessions import person_of

CLIP_ESTIMATE_CHARS = 20  # the length a word's clip is priced at
RATE = 30  # clips a guest's local reader makes in WINDOW seconds
WINDOW = 600.0
CLIP_CAP_USD = 0.25  # what a guest may spend a calendar month hearing words with paid readers
INLINE_WAIT = 15.0  # seconds a request waits for its clip before answering 202
CLIP_PREFIX = "Clip: "  # what a clip's ledger entry starts with
LINE_BAD = "line must name a character of this book"
MIN_CLIP_USD = 0.0001  # a paid clip is never free in the books: the provider's price rounds a word down to nothing
AHEAD_STOP = 20  # a guest who has used this many of the RATE gets no more clips asked ahead: pressed ones keep room
SKIPPED = {"clip_id": "", "state": "skipped"}  # a clip asked ahead that isn't asked: nothing is said to the person


def too_many(seconds: int) -> str:
    """The refusal of a clip past the limit, with the real wait."""
    minutes = math.ceil(seconds / 60)
    return f"That's a lot of clips. Try again in {'a minute' if minutes <= 1 else f'{minutes} minutes'}."
USE_GONE = "That sentence isn't in the book any more."
SAMPLE_BAD = "A reader's sample is the book's own line: it takes no sentence and no tag."
NO_LINE = "This book has no text to read."
CLIP_CAP_REACHED = "You've used this month's $0.25 for hearing words with paid readers."
clock = time.monotonic  # tests move it


def routes(ApiError, state) -> list[Route]:
    names = words.Names()

    def clip_usd(engine: str):
        """What one word costs to hear: 0 on this machine, the provider's price on a paid reader (None: no price, or a
        reader this studio doesn't know, which hides nothing)."""
        from folivox.tts import cost
        from folivox.ui.capabilities import engine_caps

        if not engine:
            return 0
        try:
            caps = engine_caps(engine)
        except Exception:  # noqa: BLE001 — an unknown reader name, a stale one from an older page
            return None
        if caps.local:
            return 0
        return cost.estimate_with(engine, CLIP_ESTIMATE_CHARS, {"takes": 1, "qa": False}).get("usd")

    def works_of(book_id: str) -> list[tuple[str, Path]]:
        """The book's renders as (job id, work folder), the latest first, each folder once: the jobs this run of the
        studio knows, then the ended renders its queue keeps across a restart (folivox.ui.v2.jobs, keep_work)."""
        works: dict[Path, str] = {}
        for j in reversed(list(state.manager.jobs.values())):  # the jobs are kept in start order
            if j.book_id == book_id and j.opts is not None:
                works.setdefault(j.opts.resolved_work_dir(), j.id)
        for e in sorted(state.queue.entries(None), key=lambda e: -e.created):
            if e.book_id == book_id and e.payload.get("work_dir"):
                works.setdefault(Path(e.payload["work_dir"]), e.job_id or "")
        return [(jid, work) for work, jid in works.items()]

    def rows_of(book_id: str, show_all: bool, keep: tuple[str, ...] = ()) -> dict:
        entry = state.book(book_id)
        owner = state.owners.owner_of("book", book_id)
        found = names.of(book_id, entry["path"], entry["book"])
        stamp = entry["path"].stat().st_mtime_ns
        listen = words.listen_of(works_of(book_id))
        out = words.words_of(state.data_dir, book_id, owner, entry["book"], stamp, found, show_all, keep, listen)
        if any(r.get("listen") for r in out["words"]):
            # each place names its render's entry and title, so the row's Listen pill opens that render's places
            renders = {e.job_id: e for e in state.queue.entries(None) if e.job_id and e.book_id == book_id}
            for r in out["words"]:
                for item in r.get("listen", ()):
                    e = renders.get(item["job"])
                    item["entry"], item["title"] = (e.id, e.label) if e is not None else (None, None)
        return out

    async def get_words(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        usd = clip_usd(request.query_params.get("engine", ""))
        out = await asyncio.to_thread(rows_of, bid, request.query_params.get("all") == "1")
        owner = state.owners.owner_of("book", bid)
        known = state.people.get(owner)
        person = {"id": owner, "name": known.name if known else owner}  # whose list "yours" is: the book's owner's
        return JSONResponse({**out, "clip_usd": usd, "person": person})

    def save(bid: str, word: str, say: str, scope: str, who: str | None = None, phonemes: str | None = None) -> dict:
        state.book(bid)
        owner = state.owners.owner_of("book", bid)
        path = words.person_file(state.data_dir, owner) if scope == "yours" else words.book_file(state.data_dir, bid)
        if say:  # a typed respelling replaces the whole entry, hidden phonemes too; a pick by ear writes both
            say = words.check_say(word, say, phonemes)
        before = next((r.say for r in words.listed(path) if r.word.lower() == word.lower()), "")
        warnings = words.set_entry(path, word, say)
        # the automatic re-make (Wave 2, Q3): a changed respelling makes the parts that read it again, after a settle.
        # Only the book's owner starts one: the studio owner editing a guest's words re-makes nothing (review I2)
        pending = state.remakes.saved(owner, word, before, say, scope, bid) \
            if before != say and (who is None or who == owner) else None
        row = next((r for r in rows_of(bid, True, (word,))["words"] if r["word"].lower() == word.lower()), None)
        if row is None:  # a word taken off that was never listed
            heard = word.lower() in words.heard(state.data_dir, bid)
            row = {"word": word, "count": 0, "say": "", "from": None, "heard": heard}
        return {**row, "warnings": warnings, "remake": pending}

    async def put_word(request: Request):
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("say", ""), str):
            raise ApiError("say must be text", 400)
        phonemes = body.get("phonemes")
        if phonemes is not None and (not isinstance(phonemes, str) or not phonemes.strip()):
            raise ApiError("phonemes must be text", 400)
        try:
            word = words.check_word(request.path_params["word"])
            if body.get("scope") not in ("yours", "book"):
                raise ApiError(words.SCOPE_BAD, 400)
            out = await asyncio.to_thread(save, bid, word, body.get("say", "").strip(), body["scope"],
                                          person_of(request).id, phonemes)
        except words.WordError as e:
            raise ApiError(str(e), 400) from None
        return JSONResponse(out)

    # ---- a person's list, to take away and to bring back ------------------------------------------------------------
    def list_of(request: Request) -> Person:
        """Whose list: the caller's own, or (the owner only) the one `person` names."""
        me = person_of(request)
        named = request.query_params.get("person")
        if named is None or named == me.id:
            return me
        if me.id != OWNER_ID:
            raise ApiError(v2_routes.OWNERS_ONLY, 403)
        person = state.people.get(named)
        if person is None:
            raise ApiError("Not found", 404)
        return person

    async def export_words(request: Request):
        person = list_of(request)
        kind = request.query_params.get("format", "")
        if kind not in ("csv", "pls"):
            raise ApiError(words.FORMAT_BAD, 400)
        lang = "en"
        bid = request.query_params.get("book_id")
        if bid:
            require(request, "book", bid)
            lang = (await asyncio.to_thread(state.book, bid))["book"].lang
        rows = await asyncio.to_thread(words.listed, words.person_file(state.data_dir, person.id))
        name = f"folivox-words-{v2_routes.slug(person.name) or person.id}.{kind}"
        text = words.to_csv(rows) if kind == "csv" else words.to_pls(rows, lang)
        media = "text/csv; charset=utf-8" if kind == "csv" else "application/pls+xml"
        return Response(text.encode("utf-8"), media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    async def import_words(request: Request):
        person = list_of(request)
        form = await request.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            raise ApiError(words.FILE_BAD, 400)
        data = await f.read(words.PRONOUNCE_LIMIT * 4 + 1)
        replace = form.get("replace") == "true"

        def load() -> dict:
            rows, refused = words.read_import(data)
            got = words.merge(words.person_file(state.data_dir, person.id), rows, refused, replace)
            return {"added": got.added, "replaced": got.replaced, "kept": got.kept,
                    "refused": [asdict(r) for r in got.refused]}

        try:
            return JSONResponse(await asyncio.to_thread(load))
        except words.WordError as e:
            raise ApiError(str(e), 400) from None

    # ---- clips ------------------------------------------------------------------------------------------------------
    lane = state.lane
    book_lock = threading.RLock()  # held from a clip's submit until its bookkeeping is registered: its hooks wait
    # clip id -> {"rid": a held reservation or None, "limited": when it counts to the rate: "start" (pressed), "play"
    # (asked ahead: when its audio is fetched) or None (the owner's)}
    infos: dict[str, dict] = {}
    cached: set[str] = set()  # clips that were already made: they ended without starting
    # a guest's clips asked ahead and not played yet, filed when asked: (person, cache key) -> when, and the clips that
    # play that sound (the one asked ahead, and any later cache hit on it, pressed or asked ahead); counted once, when
    # one of them is first played, and toward AHEAD_STOP until then
    owed: dict[tuple[str, str], dict] = {}
    owed_by: dict[str, tuple[str, str]] = {}  # clip id -> its (person, cache key) in owed

    def owe(clip_id: str, pid: str, key: str, fresh: bool) -> None:
        """File a clip under its sound (call with book_lock held): a new one asked ahead, or a hit on one owed."""
        k = (pid, key)
        if fresh:
            owed.setdefault(k, {"t": clock(), "ids": set()})
        if k in owed:
            owed[k]["ids"].add(clip_id)
            owed_by[clip_id] = k
        if len(owed) > 2000:  # forget sounds whose clips the lane has forgotten
            for gone in [x for x, e in owed.items() if all(lane.get(c) is None for c in e["ids"])]:
                for c in owed.pop(gone)["ids"]:
                    owed_by.pop(c, None)

    def unowe(clip_id: str) -> tuple[str, str] | None:
        """A clip that won't be played (cancelled, failed) leaves its sound; the sound goes with its last clip."""
        k = owed_by.pop(clip_id, None)
        if k is not None and k in owed:
            owed[k]["ids"].discard(clip_id)
            if not owed[k]["ids"]:
                del owed[k]
        return k
    made: dict[str, list[float]] = {}  # person id -> when each of their rate-limited clips began

    def on_start(clip) -> None:
        with book_lock:
            info = infos.get(clip.id)
            if info is not None and info["limited"] == "start":
                made.setdefault(clip.pid, []).append(clock())

    def on_end(clip) -> None:
        with book_lock:
            info = infos.pop(clip.id, None)
            if clip.state != "done":
                unowe(clip.id)
            if info is None or clip.cached:
                cached.add(clip.id)  # a cached clip ends with no start: nothing is counted, a hold is let go
                if len(cached) > 2000:
                    cached.intersection_update(c for c in list(cached) if lane.get(c) is not None)
                if info is not None and info["rid"]:
                    state.ledger.release(info["rid"])
            else:
                if info["rid"]:
                    if clip.state == "done":
                        state.ledger.settle(info["rid"], max(clip.usd, MIN_CLIP_USD))
                    elif clip.usd > 0:  # failed after the provider made the audio: what it recorded was spent
                        state.ledger.settle(info["rid"], clip.usd)
                    else:
                        state.ledger.release(info["rid"])
        if clip.state == "done" and clip.as_written:
            words.mark_heard(state.data_dir, clip.book_id, clip.word)

    lane.on_start, lane.on_end = on_start, on_end

    def clip_options(person: Person, book_id: str, engine: str, voice: str):
        """The options a clip is made with, as a preview of the book would be, with its voice's id and stamp."""
        options = preflight.applicable_options(engine, {"qa": False, "speed": 1.0, "takes": 1})
        options.update({"tts": engine, "qa": False, "speed": 1.0, "takes": 1})
        local = engine_caps(engine).local
        if not local:
            from folivox.tts.cloud import generator_class

            options["tts_voice"] = voice  # an online engine's voice is the provider's, not a catalog voice
            models = generator_class(engine).models  # the model the estimate prices: asking the provider takes a call
            if models:
                options["tts_model"] = models[0]["id"]
        body = {"book_id": book_id, "voice": voice if local else "", "chapters": [], "options": options,
                "acknowledged": True}  # a word sent to a provider is capped and billed to the person's allowance
        opts = state.core.build_options(body, state.book(book_id), "preview")
        stamp = voice
        if local:
            try:
                stamp = cliplane.voice_stamp(opts.voice_wav, opts.voice_text or "") if opts.voice_wav else ""
            except OSError:
                stamp = ""
        return opts, voice, stamp

    def used(pid: str) -> int:
        """The person's rate-limited clips in the window."""
        now = clock()
        with book_lock:
            return sum(1 for t in made.get(pid, ()) if t > now - WINDOW)

    def owing(pid: str) -> int:
        """The person's clips asked ahead in the window and not played yet: made, being made or waiting."""
        now = clock()
        with book_lock:
            return sum(1 for (p, _), e in owed.items() if p == pid and e["t"] > now - WINDOW)

    def wait_of(pid: str) -> int | None:
        """Whole seconds until the oldest rate-limited clip of this person leaves the window (None: not limited)."""
        now = clock()
        with book_lock:
            recent = [t for t in made.get(pid, ()) if t > now - WINDOW]
            made[pid] = recent
            return max(1, math.ceil(recent[0] + WINDOW - now)) if len(recent) >= RATE else None

    def checked(person: Person, body: dict):
        """Everything a clip asks for, checked: the word, say, reader and voice. Raises ApiError."""
        if body.get("line") is not None:  # a character's own line, for the cast's ▶: no word, no say
            sid = body["line"].get("speaker") if isinstance(body["line"], dict) else None
            if isinstance(sid, bool) or not isinstance(sid, int) or sid < 1 \
                    or any(body.get(k) is not None for k in ("sample", "use", "tone")):
                raise ApiError(LINE_BAD, 400)
            return ("", None, *reader_of(person, body))
        if body.get("sample") is not None:  # a reader's sample of the book's line (Try another reader): no word, no say
            if body["sample"] is not True or body.get("use") is not None or body.get("tone") is not None:
                raise ApiError(SAMPLE_BAD, 400)
            return ("", None, *reader_of(person, body))
        tone = body.get("tone")
        if tone is not None:  # a sentence with an expression tag, or without it: no word, no say
            return (f"tone:{tone.get('b', '')}:{tone.get('at', '')}" if isinstance(tone, dict) else "", None,
                    *reader_of(person, body))
        try:
            word = words.check_word(body["word"] if isinstance(body.get("word"), str) else "")
            say = body.get("say")
            if say is not None and not isinstance(say, str):
                raise ApiError("say must be text", 400)
            say = (say or "").strip()
            phonemes = body.get("phonemes")
            if phonemes is not None and (not isinstance(phonemes, str) or not phonemes.strip()):
                raise ApiError("phonemes must be text", 400)
            if say or phonemes:  # a pick by ear (or a word set by sound alone): its phonemes, as the entry holds them
                say = words.check_say(word, say, phonemes)
        except words.WordError as e:
            raise ApiError(str(e), 400) from None
        return (word, say or None, *reader_of(person, body))

    def reader_of(person: Person, body: dict):
        """The reader and voice a clip asks for, checked: (engine, caps, voice). Raises ApiError."""
        owner = person.id == OWNER_ID
        engine = str(body.get("engine") or person.default_engine)
        voice = str(body.get("voice") or "")
        if not owner and engine not in person.engines:
            raise ApiError(preflight.ENGINE_NOT_ALLOWED, 403)
        try:
            caps = engine_caps(engine)
        except ProviderError:
            raise ApiError(preflight.ENGINE_NOT_INSTALLED_OWNER if owner else preflight.ENGINE_NOT_INSTALLED,
                           412) from None
        env = preflight.studio_env(state)
        why = preflight.readiness(person, caps, env)
        if why:
            raise ApiError(why, 412)
        if (refused := preflight.licence_gate(person, engine, env)) is not None:
            raise ApiError(refused.message, 412)
        if caps.local:
            if not voice:
                raise ApiError(cliplane.NO_VOICE, 400)
            entry = env.voice(person, voice)
            if entry is None:
                raise ApiError("Not found", 404)
            why = env.voice_reason(entry, engine)
            if why:
                raise ApiError(why, 409)
        elif not voice:
            raise ApiError(cliplane.NO_VOICE, 400)
        elif preflight.kept_from(person, engine, voice, env):
            raise ApiError(preflight.OWNERS_CLOUD_VOICE, 409)
        return engine, caps, voice

    def start_clip(person: Person, body: dict):
        """A clip asked for: a JSON error answer, or the clip made (or found made) and submitted."""
        word, say, engine, caps, voice = checked(person, body)
        bid = str(body.get("book_id") or "")
        entry = state.book(bid)
        opts, voice_id, stamp = clip_options(person, bid, engine, voice)
        tone = tags_routes.tone_of(state, bid, body.get("tone"), ApiError) if body.get("tone") is not None else None
        context = None
        if body.get("line") is not None:  # the character's own line, from the book: the browser never sends its text
            from folivox.voices.character_voice import sample_texts

            markup = tags_routes._load(state, bid)
            sid = body["line"]["speaker"]
            if markup.speaker(sid) is None:
                raise ApiError(LINE_BAD, 400)
            context = sample_texts(markup, entry["book"].chapters(markup.depth), sid, entry["book"].lang)[0]
        elif body.get("sample") is True:  # the line the readers are compared on, read as the book would read it
            from folivox.ui.reader_pick import sample_line

            context = sample_line(entry["book"])
            if not context:
                raise ApiError(NO_LINE, 400)
        elif body.get("use") is not None:  # a sentence of the book, named by id: the browser never sends book text
            if tone is not None or not isinstance(body["use"], str):
                raise ApiError("use must be a sentence id", 400)
            if body["use"] == SAY_IT:  # no sentence of the book takes the entry: a short one built to say it in
                context = say_it(word)
            else:
                found = use_by_id(entry["book"], word, body["use"])
                if found is None:
                    raise ApiError(USE_GONE, 404)
                context = found.text
        req = cliplane.ClipRequest(person.id, bid, word, say, opts, voice_id, stamp, entry["book"].lang, tone,
                                   context=context, ahead=body.get("ahead") is True)
        guest = person.id != OWNER_ID
        try:
            prep = lane.prepare(req)
        except cliplane.NotReady:
            raise ApiError(preflight.ENGINE_NOT_INSTALLED if guest else preflight.ENGINE_NOT_INSTALLED_OWNER,
                           412) from None
        rid, limited = None, None
        if prep.cached is None:
            # a guest's clips on any reader count to the 30 (one asked ahead when it is played); the owner has no limit
            limited = ("play" if req.ahead else "start") if guest else None
            if req.ahead:
                if guest and used(person.id) + owing(person.id) >= AHEAD_STOP:  # made and unplayed bound it too
                    return JSONResponse(SKIPPED)
            elif guest and (retry := wait_of(person.id)) is not None:
                return JSONResponse({"error": too_many(retry)}, status_code=429, headers={"Retry-After": str(retry)})
            if not caps.local:
                from folivox.tts import cost

                usd = cost.estimate_with(engine, len(prep.text.text), {"takes": 1, "qa": False}).get("usd")
                usd = max(MIN_CLIP_USD, math.ceil(usd * 10_000 - 1e-6) / 10_000) if usd is not None else 0.0
                # the cap check and the reserve are not atomic: a burst can pass the cap by at most one clip
                if guest and state.ledger.month_spend(person, CLIP_PREFIX) + usd > CLIP_CAP_USD + 1e-9:
                    problem = preflight.Problem("clip_cap", CLIP_CAP_REACHED, True, None)
                    return JSONResponse({"problems": [asdict(problem)]}, status_code=422)
                try:  # the owner holds nothing: the clip's cost is recorded when it ends
                    rid = state.ledger.reserve(person, usd if guest else 0.0, f"{CLIP_PREFIX}{word}")
                except OverAllowance as e:
                    return JSONResponse({"problems": [asdict(preflight.over_allowance(usd, e.left))]},
                                        status_code=422)
        try:
            with book_lock:
                clip = lane.submit(req, prep)
                new = not clip.cached and clip.id not in infos  # not made before, not joined to a clip already asked
                if not new:  # made before, or joined to the same clip: nothing new is held
                    if rid:
                        state.ledger.release(rid)
                else:
                    infos[clip.id] = {"rid": rid, "limited": limited}
                # asked ahead: owed from now, before its audio can be fetched; a hit on an owed sound joins it
                if guest:
                    owe(clip.id, person.id, prep.key, fresh=limited == "play" and new)
        except cliplane.AheadSkipped:
            if rid:
                state.ledger.release(rid)
            return JSONResponse(SKIPPED)
        except BaseException as e:
            if rid:
                state.ledger.release(rid)
            if isinstance(e, cliplane.ClipError):
                raise ApiError(str(e), 503) from None
            raise
        return clip

    def item(clip, person: Person) -> dict:
        out: dict = {"clip_id": clip.id, "state": clip.state}
        if clip.state == "done":
            out.update(url=f"/api/v2/clips/{clip.id}/audio", cached=clip.cached or clip.id in cached)
        elif clip.state == "error":
            out["error"] = clip.error or cliplane.FAILED  # always one of the lane's own strings, for everyone
        elif clip.state in ("waiting", "making"):
            out["wait"] = {"reason": clip.reason, "seconds": clip.seconds}
        return out

    def clip_of(request: Request):
        clip = lane.get(request.path_params["clip_id"])
        person = person_of(request)
        if clip is None or (person.id != OWNER_ID and clip.pid != person.id):
            raise ApiError("Not found", 404)
        return clip

    async def post_clip(request: Request):
        body = await request.json()
        if not isinstance(body, dict):
            raise ApiError("The request body must be a JSON object", 400)
        require(request, "book", str(body.get("book_id") or ""))
        person = person_of(request)
        clip = await asyncio.to_thread(start_clip, person, body)
        if isinstance(clip, JSONResponse):
            return clip
        if body.get("ahead") is not True:  # one asked ahead is answered at once: no thread waits for it
            await asyncio.to_thread(clip.done.wait, INLINE_WAIT)
        return JSONResponse(item(clip, person), status_code=200 if clip.done.is_set() else 202)

    async def get_clip(request: Request):
        return JSONResponse(item(clip_of(request), person_of(request)))

    async def clip_audio(request: Request):
        clip = clip_of(request)
        if clip.state != "done":
            raise ApiError(v2_routes.NOT_READY, 409)
        with book_lock:
            k = owed_by.get(clip.id)
            if k is not None and k in owed:  # a sound asked ahead counts once, when one of its clips is first played
                for c in owed.pop(k)["ids"]:
                    owed_by.pop(c, None)
                made.setdefault(k[0], []).append(clock())
        if clip.path is None or not Path(clip.path).exists():
            raise ApiError("Not found", 404)
        return FileResponse(clip.path, media_type="audio/flac", headers={"Cache-Control": "private, max-age=86400"})

    async def delete_clip(request: Request):
        clip = clip_of(request)
        await asyncio.to_thread(lane.cancel, clip.id)
        return JSONResponse(item(clip, person_of(request)))

    async def listen_audio(request: Request):
        """A flagged take of the book (Words to check's "listen"), from whichever of its renders holds it."""
        bid, key = request.path_params["book_id"], request.path_params["key"]
        require(request, "book", bid)
        if not re.fullmatch(r"[0-9a-f]{16,64}", key):
            raise ApiError("Unknown take", 404)
        path = next((p for _, work in await asyncio.to_thread(works_of, bid)
                     if (p := work / "audio" / f"{key}.flac").is_file()), None)
        if path is None:
            raise ApiError("Unknown take", 404)
        return FileResponse(path, media_type="audio/flac", headers={"Cache-Control": "private, max-age=86400"})

    return [Route("/api/v2/words/export", export_words, methods=["GET"]),
            Route("/api/v2/books/{book_id}/words/takes/{key}", listen_audio, methods=["GET"]),
            Route("/api/v2/words/import", import_words, methods=["POST"]),
            Route("/api/v2/books/{book_id}/words", get_words),
            Route("/api/v2/books/{book_id}/words/{word}", put_word, methods=["PUT"]),
            Route("/api/v2/clips", post_clip, methods=["POST"]),
            Route("/api/v2/clips/{clip_id}", get_clip, methods=["GET"]),
            Route("/api/v2/clips/{clip_id}", delete_clip, methods=["DELETE"]),
            Route("/api/v2/clips/{clip_id}/audio", clip_audio, methods=["GET"])]
