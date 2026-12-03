"""The studio's reference clip checks (folivox.voices.check): one voice at a time, on a thread of their own.

GPU sharing: Whisper runs on the GPU when the studio is idle and on the CPU while a job holds it; the test renders go
through the clip lane under a line of their own (``check:<person>``), so they follow the lane's rules (a render's
server when sharing is safe, else they wait) and a reader's word clips never cancel them. Embeddings run on the CPU.
"""
from __future__ import annotations

import asyncio
import collections
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from folivox import diag
from folivox import voices as catalog
from folivox.voices import check as checking

Status = Literal["none", "waiting", "running", "done", "failed"]
CHECK_WAIT = 600.0  # seconds a test render may wait for the reader (a long render on a server it may not share)
NO_READER = "No reader on this computer can make a test now."
READER_BUSY = "The reader was busy for too long. Check again later."
RENDER_FAILED = "The test couldn't be made."


class Checks:
    def __init__(self, state, services: dict | None = None):
        self.state, self.services = state, services or {}
        self._lock = threading.Lock()
        self._waiting: collections.deque[tuple[str, str]] = collections.deque()
        self._finders: dict[str, Callable] = {}  # a key that is not a user voice's id: how to find its voice (drafts)
        self._running: str | None = None
        self._failed: set[str] = set()
        self._worker: threading.Thread | None = None
        self._closed = False
        self._asr: tuple[tuple[str, str | None], object] | None = None
        self._progress: dict = {}  # the running check's stage, and the wait of a test line not yet made

    # -- asking ----------------------------------------------------------------------------------------------------
    def queue(self, voice_id: str, pid: str, find: Callable | None = None) -> None:
        """Check the voice (for ``pid``, whose reader makes the test renders); a voice waiting or running already is
        left where it is. ``find``: how to find a voice that is not a user voice (a draft), by this key."""
        with self._lock:
            if find is not None:
                self._finders[voice_id] = find
            if self._closed or voice_id == self._running or any(v == voice_id for v, _ in self._waiting):
                return
            self._failed.discard(voice_id)
            self._waiting.append((voice_id, pid))
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, daemon=True, name="folivox-clip-checks")
                self._worker.start()

    def status(self, voice_id: str) -> Status:
        with self._lock:
            if voice_id == self._running:
                return "running"
            if any(v == voice_id for v, _ in self._waiting):
                return "waiting"
            if voice_id in self._failed:
                return "failed"
        entry = self._find(voice_id)
        report = checking.load(entry) if entry is not None else None
        return "done" if report is not None and report.complete else "none"

    def progress(self, voice_id: str) -> dict | None:
        """The running check's stage (transcript, sound, likeness, proposals) and, while a test line waits for the
        reader, the lane's reason and seconds."""
        with self._lock:
            return dict(self._progress) if voice_id == self._running else None

    def waiting(self) -> int:
        with self._lock:
            return len(self._waiting) + (self._running is not None)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._waiting.clear()

    # -- the worker -------------------------------------------------------------------------------------------------
    def _run(self) -> None:
        while True:
            with self._lock:
                if self._closed or not self._waiting:
                    self._running, self._worker, self._asr = None, None, None  # the model goes with the batch
                    return
                vid, pid = self._waiting.popleft()
                self._running, self._progress = vid, {"stage": "transcript", "wait": None}
            try:
                entry = self._find(vid)
                if entry is not None:
                    self._check(entry, pid, vid)
            except Exception as e:  # noqa: BLE001 — one voice's check failing must not stop the others
                if self._find(vid) is not None:
                    diag.event("clip check failed", level=40, exc_info=True, voice=vid, error=str(e))
                    with self._lock:
                        self._failed.add(vid)
            finally:
                with self._lock:
                    self._running = None

    def _find(self, key: str):
        find = self._finders.get(key)
        return find() if find is not None else _user_voice(key)

    def forget(self, key: str) -> None:
        """A draft added or gone: its waiting check is dropped."""
        with self._lock:
            self._waiting = collections.deque((v, p) for v, p in self._waiting if v != key)
            self._finders.pop(key, None)
            self._failed.discard(key)

    def _check(self, entry, pid: str, key: str) -> None:
        from folivox.tts.voice import good_range
        from folivox.voices.likeness import default_embedder

        engine = self.reader_for(pid, entry)
        embedder = self.services["embedder"] if "embedder" in self.services else default_embedder()

        def stage(name: str) -> None:
            with self._lock:
                self._progress = {"stage": name, "wait": None}

        checking.run(entry, asr=self._transcriber(entry.lang),
                          speak=None if engine is None else self._speaker(pid, entry.id, engine),
                     embedder=embedder, engine_range=good_range(engine), progress=stage)

    def _transcriber(self, lang: str):
        """The QA Whisper (temperature 0): on the CPU while a job holds the GPU; None when this studio has none."""
        from folivox.qa.asr import ASRUnavailable

        device = "cpu" if self.state.manager.busy() else None
        if self._asr is not None and self._asr[0] == (lang, device):
            return self._asr[1]
        try:
            if "check_asr" in self.services:
                asr = self.services["check_asr"](lang, device)
            elif "asr" in self.services:
                asr = self.services["asr"](lang)
            else:
                from folivox.qa import asr as recognisers

                if not recognisers.installed():
                    return None
                asr = recognisers.ASR_PROVIDERS.create("auto", language=lang, **({"device": device} if device else {}))
        except ASRUnavailable:
            return None
        self._asr = ((lang, device), asr)
        return asr

    def reader_for(self, pid: str, entry) -> str | None:
        """The local reader the test renders are made with: the person's own when it can read the voice now, else
        CosyVoice 3; None when neither can."""
        from folivox.providers import ProviderError
        from folivox.ui import preflight
        from folivox.ui.capabilities import engine_caps

        person = self.state.people.get(pid)
        if person is None:
            return None
        env = preflight.studio_env(self.state)
        for engine in dict.fromkeys((person.default_engine, "cosyvoice3")):
            try:
                caps = engine_caps(engine)
            except ProviderError:
                continue
            if not caps.local or (person.role != "owner" and engine not in person.engines):
                continue
            try:
                if preflight.readiness(person, caps, env) or preflight.licence_gate(person, engine, env) \
                        or env.voice_reason(entry, engine):
                    continue  # a guest's reader whose licence they haven't accepted: CosyVoice 3 checks it
            except Exception:  # noqa: BLE001 — a reader that cannot say whether it is ready is not used
                continue
            return engine
        return None

    def _speaker(self, pid: str, voice_id: str, engine: str):
        from folivox.ui import cliplane

        lane = self.state.lane

        def speak(text: str, wav: Path, transcript: str, lang: str):
            import soundfile as sf

            try:
                clip = test_line(lane, pid, voice_id, engine, text, Path(wav), transcript, lang)
            except (cliplane.NotReady, cliplane.ClipError):
                raise checking.CannotSpeak(NO_READER) from None
            began = time.monotonic()
            while not clip.done.wait(0.5):
                with self._lock:
                    if self._running == voice_id:
                        self._progress["wait"] = ({"reason": clip.reason, "seconds": clip.seconds}
                                                  if clip.state == "waiting" else None)
                if time.monotonic() - began > CHECK_WAIT:
                    lane.cancel(clip.id)
                    raise checking.CannotSpeak(READER_BUSY)
            with self._lock:
                if self._running == voice_id:
                    self._progress["wait"] = None
            if clip.state != "done" or clip.path is None:
                raise checking.CannotSpeak(RENDER_FAILED)
            audio, sr = sf.read(str(clip.path), dtype="float32", always_2d=True)
            return audio.mean(axis=1), sr

        return speak


def test_line(lane, pid: str, key: str, engine: str, text: str, wav: Path, transcript: str, lang: str):
    """A test line said with a clip, as a plain clip on the person's check line of the lane (submitted, not awaited)."""
    from folivox.pipeline import RenderOptions
    from folivox.ui import cliplane

    opts = RenderOptions(output=wav.with_name("check.m4b"), voice_wav=wav, voice_text=transcript, lang=lang,
                         tts=engine, qa=False, max_takes=1, speed=1.0)
    req = cliplane.ClipRequest(f"check:{pid}", "", text, None, opts, f"check:{key}",
                               cliplane.voice_stamp(wav, transcript), lang, plain=True)
    return lane.submit(req, lane.prepare(req))


def _user_voice(voice_id: str):
    return next((v for v in catalog.user() if v.id == voice_id), None)


# ---- routes ---------------------------------------------------------------------------------------------------------

STALE = "This voice changed since it was checked. Check it again."
DRAFTS = "voice-checks"  # under the studio's data dir: checks of voices being made
DRAFT_HOURS = 1.0
TOKEN = re.compile(r"^[0-9a-f]{32}$")
INLINE_WAIT = 15.0  # seconds a test line request waits before answering 202
NOT_YOURS = "Only the person whose voice it is can decide this."
AUDIO_NAME = re.compile(r"^(now-\d|p-[0-9a-f]{6}|w-[0-9a-f]{6})$")
FRAGMENT_CHARS = 300  # clip_facts.Timing.fragment_s is for a fragment this long


def family_of(engine: str) -> str | None:
    """The audio.cpp family clip_facts measured for a reader."""
    if engine == "cosyvoice3":
        return "cosyvoice3"
    if engine.startswith("fish"):
        return "fish_drama3" if "drama" in engine else "fish_audio"
    from folivox.pipeline import engine_class

    return getattr(engine_class(engine), "native_family", None)  # a native-only reader (VoxCPM2)


def summary(state, entry) -> dict | None:
    """What a voice list says about a voice's check: its state, lights and open proposals (None: never checked)."""
    if entry.bundled:
        return None
    report = checking.load(entry)
    return {"state": state.checks.status(entry.id), "lights": report.lights() if report else None,
            "open": len(report.open()) if report else 0}


def drafts_dir(state) -> Path:
    return Path(state.data_dir) / DRAFTS


def draft_entry(state, token: str, pid: str | None = None):
    """The voice a draft check is about (None: no such draft, or another person's)."""
    import json

    from folivox.voices import VoiceEntry

    if not TOKEN.match(token or ""):
        return None
    where = drafts_dir(state) / token
    try:
        meta = json.loads((where / "draft.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if pid is not None and meta.get("person") != pid:
        return None
    return VoiceEntry(token, "draft", "", meta.get("lang", "en"), meta.get("transcript", ""),
                      path=where / "voice.flac")


def add_from_draft(state, person, token: str, vid: str, *, name: str, gender: str, window: str, transcript: str,
                   engine: str):
    """A voice made from a draft check: its clip, or a window it proposed (``window``: a proposal id; "" or "first":
    the draft's clip), with ``transcript`` (empty: the draft's, else what was heard). A report still true of the result
    is kept; otherwise the voice is checked again. Returns (voice, warnings). Raises KeyError for a draft that is not
    the person's, ValueError for a window it does not have or a voice with no words."""
    import shutil

    from folivox.tts.voice import load_voice, transcript_warnings

    draft = draft_entry(state, token, person.id)
    if draft is None:
        raise KeyError(token)
    where = draft.path.parent
    report = checking.load(draft)
    clip, words = draft.path, draft.transcript
    heard = next((p.transcript for p in (report.proposals if report else ()) if p.kind == "transcript"), "")
    if window and window != "first":
        p = next((p for p in (report.proposals if report else ()) if p.kind == "window" and p.id == window), None)
        if p is None:
            raise ValueError("That part of the recording is not there any more. Check it again.")
        clip, words = where / checking.RENDERS / str(p.clip), p.transcript
    text = " ".join((transcript or words or heard).split())
    if not text:
        raise ValueError("Type what you said in the recording.")
    v = catalog.add(vid, clip, text, name=name, gender=gender, lang=draft.lang)
    if (where / catalog.SOURCE_FILE).is_file():
        shutil.copyfile(where / catalog.SOURCE_FILE, v.path.parent / catalog.SOURCE_FILE)
    kept = False
    if clip == draft.path and report is not None and report.complete and text == draft.transcript:
        shutil.copyfile(draft.path, v.path)  # the very recording the report is about
        shutil.copyfile(where / checking.CHECK_FILE, v.path.parent / checking.CHECK_FILE)
        shutil.copytree(where / checking.RENDERS, v.path.parent / checking.RENDERS, dirs_exist_ok=True)
        kept = checking.load(v) is not None
    state.checks.forget(f"draft-{token}")
    shutil.rmtree(where, ignore_errors=True)
    if not kept:
        state.checks.queue(v.id, person.id)
    sample = load_voice(v.path, v.transcript)
    return v, sample.warnings_for(engine) + transcript_warnings(v.transcript, sample.duration, v.lang)


def routes(ApiError, state, *, submit, voice_item):
    from starlette.requests import Request
    from starlette.responses import FileResponse, JSONResponse
    from starlette.routing import Route

    from folivox.ui import preflight
    from folivox.ui.capabilities import voice_kind
    from folivox.ui.people import OWNER_ID
    from folivox.ui.sessions import person_of

    def visible_voice(request: Request):
        """A person's own voice, or any voice someone added for the owner; 404 otherwise (as other voice routes)."""
        vid = request.path_params["voice_id"]
        person = person_of(request)
        entry = _user_voice(vid)
        if entry is None or (person.id != OWNER_ID and state.owners.owner_of("voice", vid) != person.id):
            raise ApiError("Not found", 404)
        return entry, person

    def their_voice(request: Request):
        """A voice whose holder is asking: decisions about it are theirs alone (wave 2, Q8)."""
        entry, person = visible_voice(request)
        if state.owners.owner_of("voice", entry.id) != person.id:
            raise ApiError(NOT_YOURS, 403)
        return entry, person

    def check_json(entry, key: str | None = None) -> dict:
        key = key or entry.id
        report = checking.load(entry)
        status = state.checks.status(key)
        if report is None:  # a report being written for the voice as it is now is read as it fills in
            try:
                import json

                raw = json.loads((checking.folder(entry) / checking.CHECK_FILE).read_text(encoding="utf-8"))
                if status == "running" and raw.get("stamp") == checking.stamp_of(entry):
                    report = checking.Report.from_json(raw)
            except (OSError, ValueError, KeyError, TypeError):
                report = None
        return {"state": status, "progress": state.checks.progress(key),
                "report": report.to_json() if report else None}

    async def get_check(request: Request):
        entry, _ = visible_voice(request)
        return JSONResponse(await asyncio.to_thread(check_json, entry))

    async def post_check(request: Request):
        entry, person = visible_voice(request)
        state.checks.queue(entry.id, state.owners.owner_of("voice", entry.id))
        return JSONResponse({"state": state.checks.status(entry.id)}, status_code=202)

    def audio_of(entry, name: str):
        path = checking.folder(entry) / checking.RENDERS / f"{name}.flac"
        if not AUDIO_NAME.match(name) or not path.is_file():
            raise ApiError("Not found", 404)
        return FileResponse(path, media_type="audio/flac", headers={"Cache-Control": "private, no-cache"})

    async def check_audio(request: Request):
        entry, _ = visible_voice(request)
        return audio_of(entry, request.path_params["name"])

    def measured_gpu(e) -> float | None:
        job = state.manager.jobs.get(e.job_id) if e.job_id else None
        events = list(getattr(job, "events", None) or ())
        rtf = next((ev.get("rtf") for ev in reversed(events) if ev.get("type") == "progress"), None)
        return float(rtf) if rtf else None

    def offer(entry, pid: str) -> dict:
        from folivox.tts.cloud import CHARS_PER_SECOND
        from folivox.ui import clip_facts

        latest: dict = {}
        for e in state.queue.entries(pid):
            if e.kind == "render" and e.state == "done" and e.payload.get("voice") == entry.id:
                if e.book_id not in latest or e.created > latest[e.book_id].created:
                    latest[e.book_id] = e
        env = preflight.studio_env(state)
        books = []
        for e in sorted(latest.values(), key=lambda e: e.created):
            p = e.payload
            try:
                est = env.estimate(e.book_id, p["engine"], list(p["chapters"]), "render", dict(p["options"]))
            except Exception:  # noqa: BLE001 — a book that is gone is not offered
                continue
            rtf = measured_gpu(e)
            if rtf is not None:
                gpu = rtf * est.seconds
            else:
                t = clip_facts.TIMINGS.get(family_of(p["engine"]) or "", clip_facts.DEFAULT)
                gpu = t.load_s + est.seconds * CHARS_PER_SECOND / FRAGMENT_CHARS * t.fragment_s
            books.append({"book_id": e.book_id, "title": e.label, "entry_id": e.id,
                          "audio_seconds": round(est.seconds, 1), "gpu_seconds": round(gpu), "usd": est.usd})
        usd = None if any(b["usd"] is None for b in books) else round(sum(b["usd"] for b in books), 4)
        return {"books": books, "gpu_seconds": sum(b["gpu_seconds"] for b in books), "usd": usd,
                "ahead": sum(1 for e in state.queue.entries(None) if e.state == "waiting")}

    async def get_rerender(request: Request):
        entry, _ = visible_voice(request)
        return JSONResponse(await asyncio.to_thread(offer, entry, state.owners.owner_of("voice", entry.id)))

    async def post_rerender(request: Request):
        import json

        entry, person = their_voice(request)
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("book_ids", []), list):
            raise ApiError("book_ids must be a list")
        wanted = {str(b) for b in body.get("book_ids", [])}
        latest = {b["book_id"]: b["entry_id"] for b in (await asyncio.to_thread(offer, entry, person.id))["books"]}
        jobs, problems = [], {}
        for book_id in [b for b in latest if b in wanted]:
            old = state.queue.get(latest[book_id])
            p = old.payload
            # the job as it was made, its own split, chapters and cast with it, in the new voice: the narrator's, as
            # the offer lists the renders this voice narrated (a cast keeps its characters' voices, review H1)
            plan = preflight.Plan(person=person, book_id=book_id, chapters=list(p["chapters"]), engine=p["engine"],
                                  voice=entry.id, kind="render", options=dict(p["options"]),
                                  confirm_cost=body.get("confirm_cost") is True, voices=preflight.voices_of(p))
            resp = await submit(request, plan)
            got = json.loads(resp.body)
            if resp.status_code != 202:
                problems[book_id] = got.get("problems", [])
                continue
            new = state.queue.get(got["id"])
            state.queue.update_payload(new, remake_of=old.id, remake={"voice": entry.id})
            jobs.append(got)
        return JSONResponse({"jobs": jobs, "problems": problems}, status_code=202 if jobs or not problems else 422)

    async def decide(request: Request, accept: bool):
        entry, person = their_voice(request)
        pid = request.path_params["proposal_id"]
        try:
            if accept:
                changed = await asyncio.to_thread(checking.accept, entry, pid)
            else:
                report = await asyncio.to_thread(checking.dismiss, entry, pid)
        except checking.Stale:
            raise ApiError(STALE, 409) from None
        except KeyError:
            raise ApiError("Not found", 404) from None
        if not accept:
            return JSONResponse({"report": report.to_json()})
        state.checks.queue(changed.id, person.id)
        return JSONResponse({"voice": voice_item(changed, person.default_engine, person.id),
                             "rerender": await asyncio.to_thread(offer, changed, person.id)})

    async def accept(request: Request):
        return await decide(request, True)

    async def dismiss(request: Request):
        return await decide(request, False)

    def owners_only(request: Request):
        if person_of(request).id != OWNER_ID:
            raise ApiError("Only the studio's owner can do this.", 403)

    def audited():
        return [v for v in catalog.user() if voice_kind(v, state.owners) == "recorded"]

    async def start_audit(request: Request):
        owners_only(request)
        try:
            body = await request.json()
        except ValueError:
            body = {}
        again = isinstance(body, dict) and body.get("again") is True
        n = 0
        for v in await asyncio.to_thread(audited):
            if again or state.checks.status(v.id) == "none":
                state.checks.queue(v.id, state.owners.owner_of("voice", v.id))
                n += 1
        return JSONResponse({"queued": n})

    def audit_rows() -> dict:
        remakes: dict[str, list] = {}
        for e in state.queue.entries(None):
            vid = (e.payload.get("remake") or {}).get("voice")
            if vid and e.state in ("waiting", "running"):
                remakes.setdefault(vid, []).append(e)
        rows, last = [], 0.0
        for v in audited():
            report = checking.load(v)
            if report is not None:
                last = max(last, report.checked_at)
            holder = state.owners.owner_of("voice", v.id)
            who = state.people.get(holder)
            waiting = [state.queue.position(e.id) for e in remakes.get(v.id, ()) if e.state == "waiting"]
            rows.append({"id": v.id, "name": v.name, "person": {"id": holder, "name": who.name if who else holder},
                         "state": state.checks.status(v.id), "lights": report.lights() if report else None,
                         "open": len(report.open()) if report else 0, "remaking": len(remakes.get(v.id, ())),
                         "position": min((w for w in waiting if w is not None), default=None)})
        return {"checked_at": last, "voices": rows}

    async def get_audit(request: Request):
        owners_only(request)
        return JSONResponse(await asyncio.to_thread(audit_rows))

    # ---- drafts: the check while a voice is made ------------------------------------------------------------------
    tries: dict[str, set[str]] = {}  # draft token -> the test lines made for it

    def own_draft(request: Request):
        token = request.path_params["token"]
        person = person_of(request)
        entry = draft_entry(state, token, person.id)
        if entry is None:
            raise ApiError("Not found", 404)
        return token, entry, person

    def prune_drafts() -> None:
        import shutil

        root = drafts_dir(state)
        for d in root.glob("*") if root.exists() else ():
            try:
                old = time.time() - d.stat().st_mtime > DRAFT_HOURS * 3600
            except OSError:
                continue
            if old and state.checks.status(f"draft-{d.name}") not in ("waiting", "running"):
                state.checks.forget(f"draft-{d.name}")
                tries.pop(d.name, None)
                shutil.rmtree(d, ignore_errors=True)

    async def new_draft(request: Request):
        import json
        import shutil
        import uuid

        from folivox import lang as languages
        from folivox.ui.media import MAX_UPLOAD

        person = person_of(request)
        form = await request.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            raise ApiError("No audio file in the request")
        try:
            code = languages.get(str(form.get("lang") or "en")).code
        except ValueError as e:
            raise ApiError(str(e)) from None
        data = await f.read()
        if len(data) > MAX_UPLOAD:
            raise ApiError("File is too large", 413)
        await asyncio.to_thread(prune_drafts)
        token = uuid.uuid4().hex
        where = drafts_dir(state) / token
        upload = where / ("upload" + (Path(f.filename or "").suffix.lower()[:8] or ".wav"))
        where.mkdir(parents=True)
        try:
            upload.write_bytes(data)
            entry = await asyncio.to_thread(checking.make_draft, where, upload, str(form.get("transcript") or ""),
                                            code)
        except ValueError as e:
            shutil.rmtree(where, ignore_errors=True)
            raise ApiError(str(e)) from None
        finally:
            upload.unlink(missing_ok=True)
        (where / "draft.json").write_text(json.dumps({"person": person.id, "lang": code,
                                                      "transcript": entry.transcript, "created": time.time()}),
                                          encoding="utf-8")
        state.checks.queue(f"draft-{token}", person.id, lambda: draft_entry(state, token))
        import soundfile as sf

        whole = where / catalog.SOURCE_FILE if (where / catalog.SOURCE_FILE).is_file() else entry.path
        return JSONResponse({"token": token, "seconds": round(sf.info(str(whole)).duration, 2)}, status_code=202)

    async def get_draft(request: Request):
        token, entry, _ = own_draft(request)
        got = await asyncio.to_thread(check_json, entry, f"draft-{token}")
        return JSONResponse(got)

    async def draft_audio(request: Request):
        _, entry, _ = own_draft(request)
        return audio_of(entry, request.path_params["name"])

    async def draft_transcript(request: Request):
        from folivox.voices.heard import merge

        _, entry, _ = own_draft(request)
        body = await request.json()
        use = body.get("use") if isinstance(body, dict) else None
        if not isinstance(use, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in use):
            raise ApiError("use must be a list of difference numbers")
        report = checking.load(entry)
        if report is None or not report.transcript.heard:
            raise ApiError(checking.NOTHING_TYPED, 409)
        text = merge(entry.transcript, report.transcript.heard, entry.lang, use)
        if text is None:
            raise ApiError("These words can only be taken all at once.", 409)
        return JSONResponse({"transcript": text})

    def try_item(clip) -> dict:
        out: dict = {"clip_id": clip.id, "state": clip.state}
        if clip.state in ("waiting", "making"):
            out["wait"] = {"reason": clip.reason, "seconds": clip.seconds}
        elif clip.state == "error":
            out["error"] = clip.error
        return out

    async def draft_try(request: Request):
        from folivox.ui import cliplane
        from folivox.voices.likeness import texts

        token, entry, person = own_draft(request)
        body = await request.json()
        if not isinstance(body, dict):
            raise ApiError("The request body must be a JSON object")
        report = checking.load(entry)
        clip = entry.path
        window = body.get("window")
        if window and window != "first":
            p = next((p for p in (report.proposals if report else ()) if p.kind == "window" and p.id == window), None)
            if p is None:
                raise ApiError("Not found", 404)
            clip = entry.path.parent / checking.RENDERS / str(p.clip)
        words = " ".join(str(body.get("transcript") or entry.transcript or "").split())
        if not words:
            raise ApiError("Type what you said in the recording.")
        engine = await asyncio.to_thread(state.checks.reader_for, person.id, entry)
        if engine is None:
            raise ApiError(NO_READER, 412)
        try:
            made = await asyncio.to_thread(test_line, state.lane, person.id, f"draft-{token}", engine,
                                           texts(entry.lang)[0], clip, words, entry.lang)
        except (cliplane.NotReady, cliplane.ClipError):
            raise ApiError(NO_READER, 412) from None
        tries.setdefault(token, set()).add(made.id)
        await asyncio.to_thread(made.done.wait, INLINE_WAIT)
        return JSONResponse(try_item(made), status_code=200 if made.done.is_set() else 202)

    def tried(request: Request):
        token, _, _ = own_draft(request)
        cid = request.path_params["clip_id"]
        clip = state.lane.get(cid) if cid in tries.get(token, ()) else None
        if clip is None:
            raise ApiError("Not found", 404)
        return clip

    async def get_try(request: Request):
        return JSONResponse(try_item(tried(request)))

    async def try_audio(request: Request):
        clip = tried(request)
        if clip.state != "done" or clip.path is None or not Path(clip.path).exists():
            raise ApiError("Not ready yet.", 409)
        return FileResponse(clip.path, media_type="audio/flac", headers={"Cache-Control": "private, max-age=3600"})

    return [Route("/api/v2/voices/checks", new_draft, methods=["POST"]),
            Route("/api/v2/voices/checks/{token}", get_draft),
            Route("/api/v2/voices/checks/{token}/audio/{name}", draft_audio),
            Route("/api/v2/voices/checks/{token}/transcript", draft_transcript, methods=["POST"]),
            Route("/api/v2/voices/checks/{token}/try", draft_try, methods=["POST"]),
            Route("/api/v2/voices/checks/{token}/try/{clip_id}", get_try),
            Route("/api/v2/voices/checks/{token}/try/{clip_id}/audio", try_audio),
            Route("/api/v2/voices/audit", get_audit),
            Route("/api/v2/voices/audit", start_audit, methods=["POST"]),
            Route("/api/v2/voices/{voice_id}/check", get_check),
            Route("/api/v2/voices/{voice_id}/check", post_check, methods=["POST"]),
            Route("/api/v2/voices/{voice_id}/check/audio/{name}", check_audio),
            Route("/api/v2/voices/{voice_id}/proposals/{proposal_id}/accept", accept, methods=["POST"]),
            Route("/api/v2/voices/{voice_id}/proposals/{proposal_id}/dismiss", dismiss, methods=["POST"]),
            Route("/api/v2/voices/{voice_id}/rerender", get_rerender),
            Route("/api/v2/voices/{voice_id}/rerender", post_rerender, methods=["POST"])]
