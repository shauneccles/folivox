"""What a guest reads: the studio's and the providers' words, reworded so they name no setting, key, command or
path on the server. The owner reads the raw words."""
from __future__ import annotations

import io
import json
import re
import time

import numpy as np
import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
import soundfile as sf  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from folivox import config  # noqa: E402
from folivox import voices as catalog  # noqa: E402
from folivox.pipeline import CostCapReached  # noqa: E402
from folivox.qa.asr import ASRUnavailable  # noqa: E402
from folivox.tts import builds, saved, weights  # noqa: E402
from folivox.tts.cloud import generator_class  # noqa: E402
from folivox.ui import plain, preflight  # noqa: E402
from folivox.ui.app import create_app  # noqa: E402
from folivox.voicegen.cloud import CloudError, cloud_providers  # noqa: E402
from folivox.voicegen.cloud_apis import Gemini  # noqa: E402
from folivox.voices.design import safe_texts  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.168.1.20:8765"
OWNER = {"X-Folivox-Token": TOKEN}
BOOK = ("Tale.txt", ("Chapter 1\n\n" + "Once there was a fox in a quiet village. " * 30).encode())
MAC = builds.Hardware("darwin", "arm64", 64.0, 50.0)
SETTING_WORDS = ("folivox", "config.toml", "_KEY", "FOLIVOX_", "--")  # as test_messages_have_no_cli_or_config
NO_KEY_RAW = "No API key for OpenAI: paste it under Advanced settings → API keys, or set OPENAI_API_KEY"
RAW = "Gemini rejected the API key (401). Check GEMINI_API_KEY, or requests_per_minute in config.toml, or --voice"
WARM = "A warm, unhurried older woman with a low voice and a gentle Irish lilt"


@pytest.mark.parametrize("raw,code", [
    (NO_KEY_RAW, "no_key"),
    ("OpenAI rejected the API key (401). Check OPENAI_API_KEY or save a new key", "no_key"),
    ("Gemini: rate limit reached. Wait a minute and try again.", "busy"),
    ("ElevenLabs: quota or credits exhausted — top up your account or wait for the reset", "busy"),
    ("Fragment 3 took too long (set FOLIVOX_SYNTH_TIMEOUT=seconds to wait longer)", "failed"),
    ("The render process crashed (exit code -9). Last output: /home/me/.cache/torch", "failed"),
    ("CUDA out of memory. Tried to allocate 2.00 GiB", "out_of_memory"),
    ("java.lang.OutOfMemoryError: Java heap space", "out_of_memory"),
    (plain.OUT_OF_MEMORY, "out_of_memory"),  # the studio's own sentences have their cause too
    (plain.FAILED, "failed"),
    (preflight.NO_KEY, "no_key"),
])
def test_job_errors_have_a_cause(raw, code):
    assert plain.cause(raw) == code


@pytest.mark.parametrize("raw", [
    "The transcript is too long for a 12 s recording (400 letters): it may be the text of a longer original. "
    "Clone quality drops when text and audio differ.",
    "The transcript is too short for a 12 s recording (20 letters): part of the speech is not in the text. "
    "Clone quality drops when text and audio differ.",
    "The transcript does not look like the sample language (ru): the speech recogniser may have been run in the "
    "wrong language. Choose the language of the sample and transcribe again.",
    "Something new about the transcript (zh-CN).",
])
def test_voice_warnings_in_plain_words(raw):
    said = plain.voice_warning(raw)
    assert said != raw and "transcri" not in said.lower() and not re.search(r"\([a-z]{2}(-[A-Za-z]{2})?\)", said)


def test_a_plain_voice_warning_is_kept():
    kept = "The voice sample is 7.0 s long; 10–30 s of clean speech works best."
    assert plain.voice_warning(kept) == kept


@pytest.mark.parametrize("raw,state,code", [
    ("Fragment 12 of 403 chunks failed after 3 tries", "error", "failed"),  # a count, not a status (review I5)
    ("Line 401: the text could not be read", "error", "failed"),
    ("HTTP 403 Forbidden from the provider", "error", "no_key"),
    ("status code: 401", "error", "no_key"),
    (NO_KEY_RAW, "error", "no_key"),
    ("CUDA out of memory. Tried to allocate 2.00 GiB", "error", "out_of_memory"),
    ("The native runtime for fish-s2 is not installed", "error", "native_missing"),
    ("Gemini: rate limit reached. Wait a minute and try again.", "error", "busy"),
    ("The spending cap of $1.00 was reached", "cancelled", "stopped"),
    (None, "done", None),
])
def test_a_failure_has_one_cause_for_everyone(raw, state, code):
    """Review I5: the server classifies a failure once; the page words the code for the guest and the owner alike."""
    assert plain.cause(raw, state) == code and (code is None or code in plain.CAUSES)


def test_a_stopped_job_is_stopped_and_a_running_one_has_no_cause():
    stopped = {"id": "j1", "state": "cancelled", "error": "The spending cap of $1.00 was reached; raise --max-cost"}
    assert plain.job(stopped) == {"id": "j1", "state": "cancelled", "error": None, "cause": "stopped"}
    assert plain.job({"id": "j1", "state": "running", "error": None})["cause"] is None


def test_a_guests_job_has_no_result_and_plain_error():
    raw = {"id": "j1", "kind": "render", "book_id": "b", "state": "error", "result": "/srv/books/Tale.m4b",
           "error": NO_KEY_RAW, "done_chars": 1, "total_chars": 2}
    # the cause, which the page words; no words of the server's (batch 2 re-check: one source for the words)
    assert plain.job(raw) == {"id": "j1", "kind": "render", "book_id": "b", "state": "error",
                              "error": None, "cause": "no_key", "done_chars": 1, "total_chars": 2}


def test_a_guests_events():
    assert plain.event({"type": "warning", "t": 1, "message": "set FOLIVOX_X=1"}) is None
    assert plain.event({"type": "stage", "t": 1, "name": "model", "detail": "Loading from /srv/models"}) == {
        "type": "stage", "t": 1, "name": "model"}
    assert plain.event({"type": "download", "t": 1, "name": "/root/.cache/llm.rl.pt", "done": 1, "total": 2,
                        "speed": 3.0, "eta": 4}) == {"type": "download", "t": 1, "done": 1, "total": 2, "speed": 3.0,
                                                     "eta": 4}
    assert plain.event({"type": "done", "t": 1, "result": "/srv/books/Tale.m4b"}) == {"type": "done", "t": 1}
    assert plain.event({"type": "error", "t": 1, "message": NO_KEY_RAW}) == {"type": "error", "t": 1, "cause": "no_key"}
    assert plain.event({"type": "cancelled", "t": 1, "reason": "cost_cap", "message": "raise --max-cost"}) == {
        "type": "cancelled", "t": 1, "reason": "cost_cap", "cause": "stopped"}
    progress = {"type": "progress", "t": 1, "chapter": 2, "done_chars": 10, "total_chars": 20, "text": "Once"}
    assert plain.event(progress) == progress


# -- every guest-reachable error path, end to end ----------------------------------------------------------

def strings(value):
    """Every string in a JSON value, the keys too."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def assert_plain(value) -> None:
    for s in strings(value):
        assert not any(w in s for w in SETTING_WORDS), s
        assert not s.startswith("/"), s


def wav(seconds=7.0) -> bytes:
    buf = io.BytesIO()
    t = np.arange(int(24000 * seconds)) / 24000
    sf.write(buf, (0.3 * np.sin(2 * np.pi * 180 * t)).astype("float32"), 24000, format="WAV")
    return buf.getvalue()


def until(cond, timeout=10.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.02)


class FakeGen:
    """A cloud generator: the provider's voices (a sample served only with the key), and a tone per take."""

    names = {"Kore": "Kore"}
    details = {"Kore": {"preview_url": "https://provider.example/kore.wav"}}

    def __init__(self):
        self.name, self.label, self.modes, self.mode = "gemini", Gemini.label, Gemini.modes, Gemini.modes[0]
        self.model, self.local, self.fail, self.down = Gemini.models[0]["id"], False, None, None

    def speakers(self, lang=None):
        if self.down:
            raise self.down
        return {"Kore": ("", "f")}

    def generate(self, jobs, progress=None):
        for j in jobs:
            if self.fail:
                raise self.fail
            sf.write(str(j.out), (0.2 * np.sin(np.arange(24000 * 7) / 15)).astype("float32"), 24000)
            if progress:
                progress(j, 0.1)
        return [j.out for j in jobs]


class FakeASR:
    def transcribe(self, audio, sr, *a, **k):
        return safe_texts("en")[0]


def leaky(book, opts, events):
    """A render that says everything the pipeline may say, then fails as the classic code does without a key."""
    events.warning("Fragment 2 took 300 s (set FOLIVOX_SYNTH_TIMEOUT=seconds to wait longer)")
    events.warning("`--device cuda` forces the GPU; run `folivox engines install` first")
    events.stage("model", f"Loading TTS model from {opts.output.parent}")
    events.download(str(opts.output.parent / "llm.rl.pt"), 1, 2)
    raise RuntimeError(NO_KEY_RAW)


def capped(book, opts, events):
    raise CostCapReached("The spending cap of $0.01 was reached: raise --max-cost to go on")


def finished(book, opts, events):
    events.stage("encode", f"Encoding into {opts.output}")
    return opts.output


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("FOLIVOX_OUTPUT_DIR", str(tmp_path / "audiobooks"))
    monkeypatch.delenv("FOLIVOX_CHAPTER_OUTBOX", raising=False)
    monkeypatch.delenv("FOLIVOX_WORK_DIR", raising=False)
    monkeypatch.delenv("FOLIVOX_RUNTIME", raising=False)
    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    monkeypatch.setattr("folivox.config.keychain_get", lambda n: None)
    monkeypatch.setattr(saved, "_path", lambda: tmp_path / "cloud_voices.json")
    monkeypatch.setattr(builds, "engines_root", lambda: tmp_path / "engines")
    monkeypatch.setattr(builds, "detect_hardware", lambda: MAC)
    monkeypatch.setattr(weights, "needs_download", lambda *a, **k: False)
    for cls in cloud_providers().values():
        monkeypatch.delenv(cls.key_env, raising=False)
    for name in ("gemini", "openai", "cartesia"):
        monkeypatch.setenv(generator_class(name).key_env, "k")
    config.load.cache_clear()
    gen, plays, asr = FakeGen(), [], [lambda lang: FakeASR()]
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True,
                     render=lambda b, o, e: plays.pop(0)(b, o, e),
                     services={"generator": lambda n, model="": gen, "asr": lambda lang: asr[0](lang)})
    app.state.ui.queue.start()
    p, code = app.state.ui.people.invite("Ann")
    app.state.ui.people.update(p.id, engines=["cosyvoice3", "openai", "gemini", "cartesia"], may_design=True,
                               allowance_usd=5.0)
    ann = TestClient(app, base_url=BASE, follow_redirects=False)
    assert ann.post(f"/join/{code}").status_code == 303
    yield app, ann, gen, plays, asr
    app.state.ui.queue.stop()
    config.load.cache_clear()


def test_every_guest_error_path_is_plain(studio, monkeypatch):
    app, ann, gen, plays, asr = studio
    owner = TestClient(app, base_url=BASE, follow_redirects=False, headers=OWNER)
    seen = []

    def got(r, status=200):
        assert r.status_code == status, r.text
        seen.append(r.json())
        return r.json()

    def events(eid):
        r = ann.get(f"/api/v2/jobs/{eid}/events")
        assert r.status_code == 200, r.text
        out = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
        seen.append(out)
        return out

    def ended(eid):
        until(lambda: ann.get(f"/api/v2/jobs/{eid}").json()["state"] not in ("waiting", "running"))
        return got(ann.get(f"/api/v2/jobs/{eid}"))

    book = got(ann.post("/api/v2/books", files={"file": BOOK}))["book_id"]
    render = {"book_id": book, "chapters": [1], "engine": "cosyvoice3", "voice": catalog.bundled()[0].id,
              "kind": "render", "options": {}, "confirm_cost": False}

    # a render that fails: the job entry, the job and the events stream
    plays.append(leaky)
    e = got(ann.post("/api/v2/jobs", json=render), 202)
    failed = ended(e["id"])
    assert failed["error"] is None and failed["job"]["error"] is None  # the cause only: the page words it
    assert failed["cause"] == failed["job"]["cause"] == "no_key"
    stream = events(e["id"])
    assert [x["type"] for x in stream] == ["stage", "download", "error"]
    assert stream[-1]["cause"] == "no_key" and "message" not in stream[-1]
    assert owner.get(f"/api/v2/jobs/{e['id']}").json()["error"] == NO_KEY_RAW  # the owner reads the raw words

    # a render that is stopped at the spending cap, and one that finishes: no path to the book
    plays.append(capped)
    e = got(ann.post("/api/v2/jobs", json=render), 202)
    assert ended(e["id"])["state"] == "cancelled"
    assert events(e["id"])[-1] == {"type": "cancelled", "t": pytest.approx(time.time(), abs=60),
                                   "reason": "cost_cap", "cause": "stopped"}
    plays.append(finished)
    e = got(ann.post("/api/v2/jobs", json=render), 202)
    done = ended(e["id"])
    assert done["state"] == "done" and "result" not in done["job"]
    assert [x["type"] for x in events(e["id"])] == ["stage", "done"]
    assert "result" in owner.get(f"/api/v2/jobs/{e['id']}").json()["job"]

    # an online render whose key went while it waited: the start fails with the classic words
    app.state.ui.queue.stop()
    paid = {**render, "engine": "openai", "voice": "alloy", "confirm_cost": True}
    e = got(ann.post("/api/v2/jobs", json=paid), 202)
    monkeypatch.delenv(generator_class("openai").key_env)
    app.state.ui.queue.start()
    assert ended(e["id"])["cause"] == "no_key"
    assert got(ann.get("/api/v2/jobs"))["jobs"]

    # the voice lists: a provider that fails, and one whose samples only the classic page can play
    assert set(v["id"] for v in got(ann.get("/api/v2/voices?engine=cartesia"))["voices"]) == {"Kore"}
    gen.down = CloudError(RAW, "auth")
    assert got(ann.get("/api/v2/voices?engine=gemini"), 502) == {"error": preflight.NO_KEY}
    gen.down = None

    # adding a voice where speech recognition is not installed
    def no_asr(lang):
        raise ASRUnavailable("faster-whisper is not installed: pip install 'folivox[qa]'")

    asr[0] = no_asr
    r = ann.post("/api/v2/voices", data={"name": "Ann reads", "lang": "en", "consent": "true", "transcript": ""},
                 files={"file": ("me.wav", wav(), "audio/wav")})
    assert got(r, 400) == {"error": plain.ASR_OFF}
    asr[0] = lambda lang: FakeASR()

    # voices made from a description: one refused, one that fails, one that is made
    assert got(ann.post("/api/v2/voices/design/estimate", json={"description": "short", "lang": "en"}), 400) == {
        "error": plain.DESCRIBE}
    gen.fail = CloudError(RAW, "auth")
    design = {"description": WARM, "lang": "en", "confirm_cost": True}
    e = got(ann.post("/api/v2/voices/design", json=design), 202)
    assert ended(e["id"])["cause"] == "no_key"  # a failed design words its cause on the page, as a render does
    events(e["id"])
    gen.fail = None
    e = got(ann.post("/api/v2/voices/design", json=design), 202)
    made = ended(e["id"])
    assert made["state"] == "done" and "result" not in made["job"]
    assert [x["type"] for x in events(e["id"])][-1] == "done"

    assert_plain(seen)
