"""The studio's reference clip checks (folivox.voices.check): one voice at a time, on a thread of their own.

GPU sharing: Whisper runs on the GPU when the studio is idle and on the CPU while a job holds it; the test renders go
through the clip lane under a line of their own (``check:<person>``), so they follow the lane's rules (a render's
server when sharing is safe, else they wait) and a reader's word clips never cancel them. Embeddings run on the CPU.
"""
from __future__ import annotations

import collections
import threading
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
        self._running: str | None = None
        self._failed: set[str] = set()
        self._worker: threading.Thread | None = None
        self._closed = False
        self._asr: tuple[tuple[str, str | None], object] | None = None

    # -- asking ----------------------------------------------------------------------------------------------------
    def queue(self, voice_id: str, pid: str) -> None:
        """Check the voice (for ``pid``, whose reader makes the test renders); a voice waiting or running already is
        left where it is."""
        with self._lock:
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
        entry = _user_voice(voice_id)
        return "done" if entry is not None and checking.load(entry) is not None else "none"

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
                self._running = vid
            try:
                entry = _user_voice(vid)
                if entry is not None:
                    self._check(entry, pid)
            except Exception as e:  # noqa: BLE001 — one voice's check failing must not stop the others
                if _user_voice(vid) is not None:
                    diag.event("clip check failed", level=40, exc_info=True, voice=vid, error=str(e))
                    with self._lock:
                        self._failed.add(vid)
            finally:
                with self._lock:
                    self._running = None

    def _check(self, entry, pid: str) -> None:
        from folivox.tts.voice import good_range
        from folivox.voices.likeness import default_embedder

        engine = self.reader_for(pid, entry)
        embedder = self.services["embedder"] if "embedder" in self.services else default_embedder()
        checking.run(entry, asr=self._transcriber(entry.lang),
                     speak=None if engine is None else self._speaker(pid, entry.id, engine),
                     embedder=embedder, engine_range=good_range(engine))

    def _transcriber(self, lang: str):
        device = "cpu" if self.state.manager.busy() else None
        if self._asr is not None and self._asr[0] == (lang, device):
            return self._asr[1]
        if "check_asr" in self.services:
            asr = self.services["check_asr"](lang, device)
        elif "asr" in self.services:
            asr = self.services["asr"](lang)
        else:
            from folivox.qa.asr import ASR_PROVIDERS

            asr = ASR_PROVIDERS.create("auto", language=lang, **({"device": device} if device else {}))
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
                if preflight.readiness(person, caps, env) or env.voice_reason(entry, engine):
                    continue
            except Exception:  # noqa: BLE001 — a reader that cannot say whether it is ready is not used
                continue
            return engine
        return None

    def _speaker(self, pid: str, voice_id: str, engine: str):
        from folivox.pipeline import RenderOptions
        from folivox.ui import cliplane

        lane = self.state.lane

        def speak(text: str, wav: Path, transcript: str, lang: str):
            import soundfile as sf

            opts = RenderOptions(output=Path(wav).with_name("check.m4b"), voice_wav=Path(wav), voice_text=transcript,
                                 lang=lang, tts=engine, qa=False, max_takes=1, speed=1.0)
            req = cliplane.ClipRequest(f"check:{pid}", "", text, None, opts, f"check:{voice_id}",
                                       cliplane.voice_stamp(wav, transcript), lang, plain=True)
            try:
                clip = lane.submit(req, lane.prepare(req))
            except (cliplane.NotReady, cliplane.ClipError):
                raise checking.CannotSpeak(NO_READER) from None
            if not clip.done.wait(CHECK_WAIT):
                lane.cancel(clip.id)
                raise checking.CannotSpeak(READER_BUSY)
            if clip.state != "done" or clip.path is None:
                raise checking.CannotSpeak(RENDER_FAILED)
            audio, sr = sf.read(str(clip.path), dtype="float32", always_2d=True)
            return audio.mean(axis=1), sr

        return speak


def _user_voice(voice_id: str):
    return next((v for v in catalog.user() if v.id == voice_id), None)
