"""The cast of a book (Characters, phase 2): who speaks in it and in which voice, Everyone else's voice, the voices
the owner kept in a provider account and shares, and the run that finds who speaks, paid from a guest's allowance."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import threading
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from folivox import markup as mk
from folivox import markup_llm as ml
from folivox import voices as catalog
from folivox.ui import book_settings, markup_routes, preflight, tags_routes
from folivox.ui.allowance import OverAllowance, money
from folivox.ui.capabilities import saved_voice_key
from folivox.ui.ownership import require
from folivox.ui.people import OWNER_ID, Person
from folivox.ui.sessions import person_of
from folivox.ui.v2.common import MARKUP_RUNNING, OWNERS_ONLY

ONLY_BOOK_OWNER = "Only the book's owner can change its cast or find who speaks in it."
VOICE_NOT_YOURS = "Pick one of your voices, a shared one or a built-in one."
MINOR_LINES = 3  # fewer lines than this: a minor character, read by Everyone else unless given a voice
GENDERS = ("f", "m", "n", "")
RUN_TASKS = ("preview", "best")  # the markup task's runs that find who speaks (the cast run)
CAST_SPEND = "cast:"  # a ledger entry's ``what`` for a cast run's spend (the People page's Characters line)
CAP_NEEDED = "Set a spending cap"
OVER_LEFT = "A cap of {cap} is more than the {left} left of your allowance."
SPEND_LINE = "Spent {spent} of a {cap} cap"
# who a guest's privacy line says the book's text goes to, by markup provider (review m5): the company, not a model
SENT_TO = {"anthropic": "Anthropic's Claude", "openai": "an OpenAI-compatible online service"}
SENT_ELSEWHERE = "an online service"
PAST_CAP = ": the last batch finished after the cap was reached"
CAP_REACHED = "This run has spent its cap. Raise the cap to go on."
NO_ALLOWANCE = "Finding who speaks is paid from an allowance, and you have none. Ask the studio's owner."
NO_PRICE = "The price of the book's model isn't known, so it can't be paid for from here."
NO_MODEL = "The book's model can't be asked right now."
BUSY = tags_routes.BUSY
PLACE_BAD = "Name a place to check, and either Sounds right or who says each of its parts"
CHANGED = "This chapter's text changed since it was marked. Find who speaks in it again first."
WHY = {  # a place to check, in words: the classic page's (rv.*), with the reader's names
    "attribution": "The text names {named}, but this is marked as {marked}'s.",
    "gender": "The text points at {says}, but this is marked as {marked}'s.",
}
WHY_UNREAD = "The model gave no usable answer for this paragraph."


def why_of(place: dict) -> str:
    words = WHY.get(place.get("code", ""))
    if words is None:
        return WHY_UNREAD
    says = {"f": "a woman", "m": "a man"}.get(place.get("says", ""), "someone else")
    return words.format(named=place.get("named", ""), marked=place.get("marked", ""), says=says)


RECORD = threading.Lock()  # one lock around every cast-run record: its spend and cap, and the batches it waits for


def run_file(data_dir: Path, book_id: str) -> Path:
    """What the book's cast run has cost so far against its cap: ``{"ask": [mode, chapters, split], "pid", "cap",
    "spent", "over", "batches": {batch id: {"pid", "ask", "price", "est", "rid"}}}``. The cap a person sets is the
    run's whole (Ruling 11): going on after a stop reserves only what is left of it. ``batches``: the Message
    Batches a run sent and nobody has collected yet, each holding its estimate against the allowance (``rid``) and
    settled at its true cost on the person who started it when it is collected (review H1, M1). ``over``: what
    batches that finished after the cap was reached took past it, over every ask (the People page)."""
    return Path(data_dir) / "cast-run" / f"{Path(book_id).name}.json"


def load_run(data_dir: Path, book_id: str) -> dict:
    try:
        raw = json.loads(run_file(data_dir, book_id).read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def save_run(data_dir: Path, book_id: str, record: dict) -> None:
    f = run_file(data_dir, book_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    part = f.with_suffix(".json.part")
    part.write_text(json.dumps(record), encoding="utf-8")
    os.replace(part, f)


def held_batches(data_dir: Path) -> set[str]:
    """The ledger holds of every batch still out (kept when the studio starts: the provider bills them all the same)."""
    out: set[str] = set()
    for f in sorted((Path(data_dir) / "cast-run").glob("*.json")):
        rec = load_run(data_dir, f.stem)
        for e in (rec.get("batches") or {}).values():
            if isinstance(e, dict) and e.get("rid"):
                out.add(str(e["rid"]))
    return out


def over_cap_of(data_dir: Path, pid: str) -> float:
    """What batches finished after the cap took past it, over all of a person's books (the owner's People view)."""
    return round(sum(float(rec.get("over") or 0.0) for f in sorted((Path(data_dir) / "cast-run").glob("*.json"))
                     if (rec := load_run(data_dir, f.stem)).get("pid") == pid), 6)


def spend_line(rec: dict) -> str | None:
    """The run's spend in words, said plainly when a batch took it past the cap."""
    cap = rec.get("cap")
    if cap is None:
        return None
    spent = float(rec.get("spent") or 0.0)
    return SPEND_LINE.format(spent=money(spent, up=False), cap=money(cap)) + (PAST_CAP if spent > cap + 1e-9 else "")


def add_spend(rec: dict, usd: float, who: str, book_id: str) -> None:
    """Add ``usd`` to the record's spend (under RECORD); what it takes past the cap is kept in ``over`` and logged."""
    cap, before = rec.get("cap"), float(rec.get("spent") or 0.0)
    rec["spent"] = after = round(before + usd, 6)
    if cap is None:
        return
    past = max(0.0, after - cap) - max(0.0, before - cap)
    if past > 1e-9:
        rec["over"] = round(float(rec.get("over") or 0.0) + past, 6)
        ml._log(logging.WARNING, f"cast run of book {book_id} for {who}: {money(past)} past its {money(cap)} cap"
                                 f"{PAST_CAP}")


def batch_lost(state, book_id: str, batch_id: str, into: str | None = None) -> None:
    """A batch of the book the provider no longer has (a 404, its results archived): nothing was collected, so its
    hold goes back (to the run's own reservation ``into`` when its run is going on) and nothing is charged. Its
    work counts as not done: a run asks it again."""
    with RECORD:
        rec = load_run(state.data_dir, book_id)
        entry = (rec.get("batches") or {}).pop(batch_id, None)
        if not isinstance(entry, dict):
            return
        if entry.get("rid"):
            state.ledger.fold(entry["rid"], into)
        save_run(state.data_dir, book_id, rec)


def batch_collected(state, book_id: str, batch_id: str, usage, counted_by: str | None,
                    into: str | None = None) -> None:
    """A Message Batch of the book was collected. One a cast run sent is charged to the person who started that run,
    at what its replies cost, and counted on that run's cap; unless ``counted_by`` is that person (their own run
    collected it: its spend is counted there and settled when it ends, and the batch's hold goes back into that
    run's reservation ``into``). Taken past the cap or the allowance, the
    true spend is recorded all the same: the provider billed it."""
    from folivox import markup_cost as mc

    with RECORD:
        rec = load_run(state.data_dir, book_id)
        entry = (rec.get("batches") or {}).pop(batch_id, None)
        if not isinstance(entry, dict):
            return
        rid = entry.get("rid")
        if entry.get("pid") == counted_by:  # the person's own run collected it: counted and settled there
            if rid:
                state.ledger.fold(rid, into)
            save_run(state.data_dir, book_id, rec)
            return
        try:
            usd = mc.Price(**entry["price"]).usd(usage) * mc.BATCH_PRICE
        except (KeyError, TypeError, ValueError, AttributeError):
            usd = float(entry.get("est") or 0.0)
        person = state.people.get(entry.get("pid"))
        if person is None:
            if rid:
                state.ledger.release(rid)
        else:
            if rid:  # held since it was sent: settled at its true cost
                state.ledger.settle(rid, usd) if usd > 0 else state.ledger.release(rid)
            elif usd > 0:
                state.ledger.charge(person, usd, f"{CAST_SPEND}{book_id}")
            if entry.get("ask") == rec.get("ask"):
                add_spend(rec, usd, person.name, book_id)
            if person.role != "owner" and state.ledger.spent(person) > person.allowance_usd + 1e-9:
                ml._log(logging.WARNING, f"cast run of book {book_id} for {person.name}: a batch collected after "
                                         f"the run took them {money(state.ledger.spent(person) - person.allowance_usd)}"
                                         " past their allowance")
        save_run(state.data_dir, book_id, rec)


def build(v2: SimpleNamespace) -> SimpleNamespace:
    ApiError, state, json_object = v2.ApiError, v2.state, v2.json_object
    # whoever collects a batch (a run, the sweep, a start after a restart) charges it here
    state.batch_collected = lambda book_id, bid, usage, by: batch_collected(state, book_id, bid, usage, by)
    state.batch_lost = lambda book_id, bid: batch_lost(state, book_id, bid)

    def seen(request: Request) -> tuple[str, Person]:
        bid = request.path_params["book_id"]
        require(request, "book", bid)
        return bid, person_of(request)

    def own(request: Request) -> tuple[str, Person]:
        """The book and the person asking, who must be its owner: 404 for a book they can't see, 403 for the studio's
        owner on a guest's book (each person finds who speaks in their own books, and casts them)."""
        bid, person = seen(request)
        if state.owners.owner_of("book", bid) != person.id:
            raise ApiError(ONLY_BOOK_OWNER, 403)
        return bid, person

    def running(bid: str) -> bool:
        t = getattr(state, "markup_tasks", {}).get(bid)
        return t is not None and t.state == "running"

    def voice_name(voice: str) -> str:
        if not voice:
            return ""
        if voice.startswith("fish:"):
            from folivox.tts import saved

            kept = saved.find("fish", voice.removeprefix("fish:"))
            return kept["name"] if kept else voice.removeprefix("fish:")
        v = catalog.find(voice)
        return v.name if v else ""

    def bible_of(bid: str) -> ml.Bible:
        f = markup_routes.book_files(state, bid)[0]
        try:
            return ml.Bible.load(f) if f.is_file() else ml.Bible()
        except ml.LLMError:
            return ml.Bible()

    def run_snapshot(bid: str, person: Person) -> dict:
        t = getattr(state, "markup_tasks", {}).get(bid)
        if t is None or t.task not in RUN_TASKS:
            return {"state": "idle"}
        snap = t.snapshot()
        keep = ("state", "task", "stage", "done", "total", "stats", "reason", "spent")
        if person.id == OWNER_ID:
            keep += ("message",)  # a guest reads no model's words (they may name it)
        return {k: snap[k] for k in keep if k in snap}

    def warning_of(person: Person, engine: str, name: str, voice: str) -> str | None:
        """Why ``engine`` can't read this voice for this person (the preflight's warning), or None."""
        try:
            return preflight.speaker_voice_why(person, engine, name, voice, preflight.studio_env(state))
        except Exception:  # noqa: BLE001 — an engine the studio doesn't have: no reader to warn about
            return None

    def cast_of(bid: str, person: Person, engine: str | None = None) -> dict:
        engine = engine or person.default_engine
        saved_now = book_settings.load(state.data_dir, bid)
        chapters = state.book(bid)["book"].chapters(saved_now.depth)
        bp, mp, _ = markup_routes.book_files(state, bid)
        try:
            markup = mk.Markup.load(mp) if mp.is_file() else mk.Markup(depth=saved_now.depth)
        except (mk.MarkupError, OSError, ValueError):
            markup = mk.Markup(depth=saved_now.depth)
        bound, _ = mk.bind(markup, chapters)
        lines: dict[int, int] = {}
        for cm in bound.chapters.values():
            for s in cm.spans:
                lines[s.speaker] = lines.get(s.speaker, 0) + 1
        bible = bible_of(bid)
        people = {c.id: c for c in bible.characters if c.id and not c.shared}
        groups = {c.id for c in bible.characters if c.id and c.shared}  # Other men, Other women: one voice each
        rows = []
        for sp in markup.speakers:
            if not sp.id:
                continue
            c = people.get(sp.id)
            n = lines.get(sp.id, 0)
            rows.append({"id": sp.id, "name": sp.name, "aliases": list(c.aliases) if c else list(sp.aliases),
                         "gender": (c.gender if c else sp.gender) or "", "age": c.age if c else "",
                         "unsure": c.unsure() if c else ["gender", "age"], "shared": sp.id in groups,
                         "voice": sp.voice, "voice_name": voice_name(sp.voice), "lines": n, "minor": n < MINOR_LINES,
                         "warning": warning_of(person, engine, sp.name, sp.voice)})
        rows.sort(key=lambda r: (-r["lines"], r["id"]))
        ee = saved_now.everyone_else
        return {"reads_kept": preflight.reads_kept(engine),
                "everyone_else": {"voice": ee, "voice_name": voice_name(ee), "narrator": not ee,
                                  "warning": warning_of(person, engine, preflight.EVERYONE_ELSE, ee)},
                "characters": rows, "unassigned": len(bible.unassigned()),
                "voices_needed": bible.voices_needed() if bible.characters else 0,
                "doubts": sum(len(cm.review) for cm in bound.chapters.values()),
                "stale": len(mk.stale_chapters(markup, chapters)), "run": run_snapshot(bid, person),
                # Mark them again (Task 20): the chapters of this split holding text marked at another, 1-based
                "stale_chapters": [j + 1 for j in mk.marked_again(
                    markup, [state.book(bid)["book"].chapters(d) for d in (1, 2, 3)], chapters)],
                "first_run": not bp.is_file()}

    async def get_cast(request: Request):
        bid, person = seen(request)
        engine = request.query_params.get("engine") or None
        return JSONResponse(await asyncio.to_thread(cast_of, bid, person, engine))

    def checked_voice(person: Person, body: dict) -> str | None:
        if "voice" not in body:
            return None
        voice = body["voice"]
        if not isinstance(voice, str) or not preflight.castable(person, voice, preflight.studio_env(state)):
            raise ApiError(VOICE_NOT_YOURS)
        return voice.strip()

    async def patch_speaker(request: Request):
        bid, person = own(request)
        sid = request.path_params["speaker"]
        body = await json_object(request)
        name, gender, age = body.get("name"), body.get("gender"), body.get("age")
        if name is not None and (not isinstance(name, str) or not name.strip() or len(name.strip()) > 60):
            raise ApiError("A name is 1 to 60 characters")
        if gender is not None and gender not in GENDERS:
            raise ApiError("gender must be f, m, n or empty")
        if age is not None and (not isinstance(age, str) or len(age) > 30):
            raise ApiError("age must be a short text")
        if running(bid):
            raise ApiError(MARKUP_RUNNING, 409)
        voice = await asyncio.to_thread(checked_voice, person, body)
        engine = request.query_params.get("engine") or person.default_engine

        def change() -> dict:
            def on_markup(m: mk.Markup):
                sp = m.speaker(sid)
                if sp is None or not sid:
                    raise ApiError("Not found", 404)
                if name is not None:
                    sp.name = name.strip()
                if voice is not None:
                    sp.voice = voice
                return sp.name, sp.voice

            now_name, now_voice = tags_routes.change_markup(state, bid, on_markup)
            if gender is not None or age is not None or name is not None:
                bp = markup_routes.book_files(state, bid)[0]
                bible = bible_of(bid)
                c = next((x for x in bible.characters if x.id == sid and not x.shared), None)
                if c is None:
                    c = ml.Character(name=now_name, id=sid)
                    bible.characters.append(c)
                if name is not None:
                    c.name = now_name
                for what, value in (("gender", gender), ("age", age)):
                    if value is not None:
                        markup_routes.correct_character(c, what, value)
                bp.parent.mkdir(parents=True, exist_ok=True)
                bible.save(bp)
            try:
                warning = preflight.speaker_voice_why(person, engine, now_name, now_voice,
                                                      preflight.studio_env(state))
            except Exception:  # noqa: BLE001 — an engine the studio doesn't have: no reader to warn about
                warning = None
            return {"id": sid, "name": now_name, "voice": now_voice, "voice_name": voice_name(now_voice),
                    "warning": warning}

        return JSONResponse(await asyncio.to_thread(change))

    async def patch_everyone_else(request: Request):
        bid, person = own(request)
        body = await json_object(request)
        if "voice" not in body:
            raise ApiError(VOICE_NOT_YOURS)
        voice = await asyncio.to_thread(checked_voice, person, body)
        now = book_settings.load(state.data_dir, bid)
        book_settings.save(state.data_dir, bid, replace(now, everyone_else=voice))
        return JSONResponse({"voice": voice, "voice_name": voice_name(voice), "narrator": not voice})

    async def kept_voices(request: Request):
        """The voices the owner kept in a provider account: every one for the owner, with whether it is shared; the
        shared ones for a guest."""
        from folivox.tts import saved

        person = person_of(request)
        engine = request.query_params.get("engine") or "fish"
        out = []
        for v in saved.listing(engine):
            shared = state.owners.meta("voice", saved_voice_key(engine, v["id"])).get("shared") is True
            if person.id == OWNER_ID or shared:
                out.append({"id": v["id"], "name": v.get("name", ""), "shared": shared})
        return JSONResponse({"voices": out})

    async def share_kept_voice(request: Request):
        from folivox.tts import saved

        if person_of(request).id != OWNER_ID:
            raise ApiError(OWNERS_ONLY, 403)
        engine, vid = request.path_params["engine"], request.path_params["voice_id"]
        body = await json_object(request)
        if not isinstance(body.get("shared"), bool):
            raise ApiError("Say whether the voice is shared")
        if saved.find(engine, vid) is None or saved.find(engine, vid)["id"] != vid:
            raise ApiError("Not found", 404)
        state.owners.set_meta("voice", saved_voice_key(engine, vid), shared=body["shared"])
        return JSONResponse({"id": vid, "shared": body["shared"]})

    def paying(request: Request) -> tuple[str, Person]:
        """The book's owner, with an allowance to pay from when a guest (the owner pays the studio's own bills)."""
        bid, person = own(request)
        if person.id != OWNER_ID and person.allowance_usd <= 0:
            raise ApiError(NO_ALLOWANCE, 403)
        return bid, person

    def model_of():
        """(llm, model, label, price) of the book's markup model, as the classic markup and the tags model ask it."""
        from folivox import config
        from folivox import markup_cost as mc
        from folivox.llm import LLMS

        provider = config.provider("llm") or LLMS.default
        model = mc.default_model(provider)
        services = getattr(state, "services", {}) or {}
        if "llm" in services:
            llm = services["llm"](None)
        else:
            llm, model = ml.make_llm(None, model or None)
        return llm, model, mc.model_label(model) or provider, mc.price_of(provider, model)

    def chapters_in(raw) -> list[int]:
        if raw in (None, ""):
            return []
        items = raw.split(",") if isinstance(raw, str) else raw
        if not isinstance(items, list):
            raise ApiError("chapters must be a list of chapter numbers")
        try:
            out = sorted({int(n) for n in items if str(n).strip()})
        except (TypeError, ValueError):
            raise ApiError("chapters must be a list of chapter numbers") from None
        if any(isinstance(n, bool) for n in items) or any(n < 1 for n in out):
            raise ApiError("chapters must be a list of chapter numbers")
        return out

    def ask_of(mode: str, chapters: list[int], depth: int) -> list:
        return [mode, chapters, depth]

    def held_out(rec: dict, pid: str, ask: list) -> float:
        """What this ask's batches still out hold: part of the run's cap, already held, so not in what is left."""
        return sum(float(e.get("est") or 0.0) for e in (rec.get("batches") or {}).values()
                   if isinstance(e, dict) and e.get("pid") == pid and e.get("ask") == ask and e.get("rid"))

    def estimate_of(bid: str, person: Person, mode: str, chapters: list[int]) -> dict:
        from folivox import config
        from folivox.llm import LLMS

        depth = book_settings.load(state.data_dir, bid).depth
        try:
            _, model, label, _ = model_of()
        except Exception:  # noqa: BLE001 — a missing key, an unknown provider: said in plain words
            raise ApiError(NO_MODEL, 409) from None
        try:
            est = markup_routes.estimate_run(state, bid, depth, None, {n - 1 for n in chapters}, None, model)
        except ml.LLMError:
            est = markup_routes.estimate_run(state, bid, depth, None, set(), None, model)
        modes = est["cost"].get("modes") or {}
        usd = {k: v.get("usd") for k, v in modes.items()}
        upper = {k: v.get("usd_max", v.get("usd")) for k, v in modes.items()}
        batch = "best_batch" in modes
        key = "preview" if mode == "preview" else ("best_batch" if batch else "best")
        left = state.ledger.left(person)
        ask = ask_of(mode, chapters, depth)
        rec = load_run(state.data_dir, bid)
        spent = float(rec.get("spent") or 0.0) if rec.get("ask") == ask else 0.0

        def ceiling_of(a: list) -> float | None:
            """The cap is the run's whole: what this ask spent, what its batches still out hold, and what is left
            (review H1). None: no limit."""
            if left is None:
                return None
            done = float(rec.get("spent") or 0.0) if rec.get("ask") == a else 0.0
            return round(done + held_out(rec, person.id, a) + left, 6)

        ceiling = ceiling_of(ask)
        by_mode = {m: ceiling_of(ask_of(m, chapters, depth)) for m in RUN_TASKS}
        top = upper.get(key)
        prefill = None if top is None else float(max(1, math.ceil(top), math.floor(spent) + 1))
        if prefill is not None and ceiling is not None:
            prefill = min(prefill, ceiling)
        provider = config.provider("llm") or LLMS.default
        # seconds as the classic page counts them for a hosted model: 20 tokens a second, a short call a quarter of a
        # reading window (index.html mkModeSecs)
        mark = (est["window_chars"] / 2.5 + 300) / 20
        read = 1000 * (est["read_chars"] or 5000) / 5000 / 20
        secs = {k: round((m["analyse"] + m.get("extra", 0) / 4) * read + m["annotate"] * mark)
                for k, m in est["modes"].items()}
        if batch:
            secs["best_batch"] = est["modes"]["best"]["batch"]["secs"]
        return {"usd": usd, "usd_max": upper, "batch": batch, "batch_secs": est["modes"]["best"]["batch"]["secs"],
                "secs": secs,
                "calls": est["modes"], "cap_prefill": prefill, "left": left, "cap_max": ceiling,
                "cap_max_by_mode": by_mode,
                "spent": spent, "stale": len(est["stale_chapters"]),
                "sent_to": SENT_TO.get(provider, SENT_ELSEWHERE),
                "label": label if person.id == OWNER_ID else None,
                "cast_spent": state.ledger.spent_on(person, CAST_SPEND)}

    async def get_run(request: Request):
        bid, person = paying(request)
        mode = request.query_params.get("mode") or "best"
        if mode not in RUN_TASKS:
            raise ApiError("mode must be preview or best")
        chapters = chapters_in(request.query_params.get("chapters"))
        return JSONResponse(await asyncio.to_thread(estimate_of, bid, person, mode, chapters))

    def cap_in(body: dict) -> float:
        cap = body.get("max_cost")
        if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not math.isfinite(cap) or cap <= 0:
            raise ApiError(CAP_NEEDED)
        return float(cap)

    async def start_run(request: Request):
        bid, person = paying(request)
        body = await json_object(request)
        mode = body.get("mode", "best")
        if mode not in RUN_TASKS:
            raise ApiError("mode must be preview or best")
        chapters = chapters_in(body.get("chapters"))
        cap = cap_in(body)
        if running(bid):
            raise ApiError(BUSY, 409)
        try:
            llm, model, _, price = await asyncio.to_thread(model_of)
        except Exception:  # noqa: BLE001 — a missing key, an unknown provider, a bad price in config.toml
            raise ApiError(NO_MODEL, 409) from None
        if price is None:  # a cap needs a price: nobody's run goes uncapped
            raise ApiError(NO_PRICE, 409)
        depth = book_settings.load(state.data_dir, bid).depth
        batch = bool(body.get("batch", True)) and mode == "best" and bool(getattr(llm, "batches", False))
        return await asyncio.to_thread(begin, bid, person, mode, chapters, depth, cap, llm, model, price, batch)

    def begin(bid: str, person: Person, mode: str, chapters: list[int], depth: int, cap: float, llm, model: str,
              price, batch: bool) -> JSONResponse:
        """Hold what is left of the cap and start the run, under the record's lock: a run still going or still
        recording its spend makes this Busy, so two starts make one run and no start reads a spend not yet recorded."""
        from folivox import markup_cost as mc

        with RECORD:
            if running(bid):
                raise ApiError(BUSY, 409)
            ask = ask_of(mode, chapters, depth)
            rec = load_run(state.data_dir, bid)
            spent = float(rec.get("spent") or 0.0) if rec.get("ask") == ask else 0.0
            remaining = round(cap - spent, 6)
            if remaining <= 0:
                return JSONResponse({"problems": [{"code": "cap_reached", "message": CAP_REACHED}]}, status_code=422)
            # this ask's batches still out are held already, and this run collects them (counted on its cap): only
            # the rest of the cap is held now; what is left is net of every hold (review M1)
            out = held_out(rec, person.id, ask)
            hold = max(0.0, round(remaining - out, 6))
            left = state.ledger.left(person)
            if left is not None and hold > left + 1e-9:
                return JSONResponse({"problems": [{"code": "over_cap", "message": OVER_LEFT.format(
                    cap=money(remaining), left=money(left + out, up=False))}]}, status_code=422)
            try:  # the owner's run is held and settled too: recorded as their spend, never limited by it
                rid = state.ledger.reserve(person, hold, f"{CAST_SPEND}{bid}")
            except OverAllowance as e:
                return JSONResponse({"problems": [{"code": "over_cap", "message": OVER_LEFT.format(
                    cap=money(remaining), left=money(e.left + out, up=False))}]}, status_code=422)
            save_run(state.data_dir, bid, {**rec, "ask": ask, "pid": person.id, "cap": cap, "spent": spent})
            budget = mc.Budget(price, remaining, hint="raise the cap to go on")
            try:
                priced = asdict(price)
            except TypeError:
                priced = None

            def on_sent(batch_id: str, est: float | None) -> None:
                """Held against the allowance from now (the provider bills it whatever happens to this run), settled
                at its true cost when collected, whoever collects it."""
                with RECORD:  # taken out of the run's own reservation: held once, not twice
                    held = state.ledger.hold_from(rid, est, f"{CAST_SPEND}{bid}") if est else None
                    now = load_run(state.data_dir, bid)
                    now.setdefault("batches", {})[batch_id] = {"pid": person.id, "ask": ask, "price": priced,
                                                               "est": est, "rid": held}
                    save_run(state.data_dir, bid, now)

            def on_collected(batch_id: str, usage) -> None:  # counted on this run's budget, settled at its end
                batch_collected(state, bid, batch_id, usage, person.id, into=rid)

            def on_lost(batch_id: str) -> None:  # nothing collected: its hold goes back to this run, its work is redone
                batch_lost(state, bid, batch_id, into=rid)

            def on_end(task) -> None:
                used = budget.usd or 0.0  # the true spend: a batch collected past the cap was billed all the same
                with RECORD:
                    if used > 0:
                        state.ledger.settle(rid, used)
                    else:
                        state.ledger.release(rid)
                    now = load_run(state.data_dir, bid)
                    if now.get("ask") == ask:  # added to what the record holds: a batch charged meanwhile stays
                        add_spend(now, used, person.name, bid)
                        save_run(state.data_dir, bid, now)

            try:
                markup_routes.run_cast(state, bid, mode, {n - 1 for n in chapters} or None, llm, model, budget,
                                       depth=depth, batch=batch, on_end=on_end, on_sent=on_sent,
                                       on_collected=on_collected, on_lost=on_lost)
            except markup_routes.Busy:
                state.ledger.release(rid)
                raise ApiError(BUSY, 409) from None
            except BaseException:  # it never started: nothing is held for it
                state.ledger.release(rid)
                raise
        return JSONResponse({"state": "running"}, status_code=202)

    async def run_state(request: Request):
        bid, person = seen(request)
        snap = run_snapshot(bid, person)
        rec = load_run(state.data_dir, bid)
        cap, spent = rec.get("cap"), float(rec.get("spent") or 0.0)
        t = getattr(state, "markup_tasks", {}).get(bid)
        going = (t.budget.usd or 0.0) if snap.get("state") == "running" and getattr(t, "budget", None) else 0.0
        ask = rec.get("ask")
        depth = book_settings.load(state.data_dir, bid).depth
        # the chapters the run asked for, so a raise goes on with the same run, whatever is offered now (review M1)
        own = {"chapters": ask[1]} if isinstance(ask, list) and len(ask) == 3 and ask[2] == depth else {}
        return JSONResponse({**snap, **own, "cap": cap, "spent_total": spent, "spent_now": round(spent + going, 6),
                             "spend_line": spend_line(rec),
                             "cap_reached": cap is not None and spent >= cap - 1e-9})

    async def cancel_run(request: Request):
        """Stop: the book's owner, or the studio's owner stopping a guest's run (who still can't start one there)."""
        bid, person = seen(request)
        if person.id != OWNER_ID and state.owners.owner_of("book", bid) != person.id:
            raise ApiError(ONLY_BOOK_OWNER, 403)
        t = getattr(state, "markup_tasks", {}).get(bid)
        if t is not None and t.task in RUN_TASKS:
            t.cancel.set()
        return JSONResponse({"ok": True})

    def parts_of(markup: mk.Markup, n: int, b: int, text: str) -> list[dict]:
        """The paragraph in the pieces each speaker reads (consecutive pieces of one speaker joined)."""
        out: list[dict] = []
        for seg in markup.segments(n, b, text):
            if out and out[-1]["speaker"] == seg.speaker:
                out[-1]["text"] += seg.text
            else:
                out.append({"text": seg.text, "speaker": seg.speaker})
        for p in out:
            sp = markup.speaker(p["speaker"]) if p["speaker"] else None
            p["name"] = sp.name if sp else ""
        return out

    def places_of(bid: str) -> list[dict]:
        depth = book_settings.load(state.data_dir, bid).depth
        chapters = state.book(bid)["book"].chapters(depth)
        mp = markup_routes.book_files(state, bid)[1]
        try:
            markup = mk.Markup.load(mp) if mp.is_file() else mk.Markup(depth=depth)
        except (mk.MarkupError, OSError, ValueError):
            return []
        bound, _ = mk.bind(markup, chapters)
        out = []
        for n, cm in sorted(bound.chapters.items()):
            for place in sorted(cm.review, key=lambda r: r.get("b", -1)):
                b = place.get("b", -1)
                if not 0 <= b < len(chapters[n].blocks):
                    continue
                out.append({"chapter": n, "b": b, "code": place.get("code", ""), "why": why_of(place),
                            "parts": parts_of(bound, n, b, chapters[n].blocks[b].text)})
        return out

    async def get_places(request: Request):
        bid, _ = seen(request)
        return JSONResponse({"places": await asyncio.to_thread(places_of, bid)})

    async def settle_place(request: Request):
        bid, _ = own(request)
        body = await json_object(request)
        n, b = body.get("chapter"), body.get("b")
        if any(isinstance(x, bool) or not isinstance(x, int) for x in (n, b)):
            raise ApiError(PLACE_BAD)
        fine = "action" in body
        if fine and body["action"] != "fine":
            raise ApiError(PLACE_BAD)
        speakers = body.get("speakers")  # one for each part, in order (review L2)
        if not fine and (not isinstance(speakers, list)
                         or any(isinstance(x, bool) or not isinstance(x, int) for x in speakers)):
            raise ApiError(PLACE_BAD)
        if running(bid):
            raise ApiError(MARKUP_RUNNING, 409)
        depth = book_settings.load(state.data_dir, bid).depth
        chapters = state.book(bid)["book"].chapters(depth)
        if not 0 <= n < len(chapters) or not 0 <= b < len(chapters[n].blocks):
            raise ApiError("Not found", 404)
        text = chapters[n].blocks[b].text

        def change(m: mk.Markup) -> None:
            cm = m.chapters.get(n)
            if cm is not None and cm.sig and cm.sig != mk.chapter_sig(chapters[n]):
                raise ApiError(CHANGED, 409)
            if not fine:
                parts = parts_of(m, n, b, text)
                if len(speakers) != len(parts) or any(sid != 0 and m.speaker(sid) is None for sid in speakers):
                    raise ApiError(PLACE_BAD)
                start = 0
                for p, sid in zip(parts, speakers, strict=True):
                    if sid != p["speaker"]:
                        m.assign(n, b, start, start + len(p["text"]), sid)
                    start += len(p["text"])
            cm = m.chapter(n)
            cm.review = [r for r in cm.review if r.get("b") != b]
            mk.stamp(m, chapters)

        await asyncio.to_thread(tags_routes.change_markup, state, bid, change)
        return JSONResponse({"places": await asyncio.to_thread(places_of, bid)})

    routes = [Route("/api/v2/books/{book_id}/cast/doubts", get_places),
              Route("/api/v2/books/{book_id}/cast/doubts", settle_place, methods=["POST"]),
              Route("/api/v2/books/{book_id}/cast/run", get_run),
              Route("/api/v2/books/{book_id}/cast/run", start_run, methods=["POST"]),
              Route("/api/v2/books/{book_id}/cast/run/state", run_state),
              Route("/api/v2/books/{book_id}/cast/run/cancel", cancel_run, methods=["POST"]),
              Route("/api/v2/books/{book_id}/cast", get_cast),
              Route("/api/v2/books/{book_id}/cast/everyone-else", patch_everyone_else, methods=["PATCH"]),
              Route("/api/v2/books/{book_id}/cast/{speaker:int}", patch_speaker, methods=["PATCH"]),
              Route("/api/v2/kept-voices", kept_voices),
              Route("/api/v2/kept-voices/{engine}/{voice_id}", share_kept_voice, methods=["PATCH"])]
    return SimpleNamespace(routes=routes)
