"""Jobs on /api/v2: checked by the preflight, queued, paid for from the allowance, and delivered per person."""
from __future__ import annotations

import io
import json
import os
import threading
import time
import zipfile
from dataclasses import replace

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from starlette.testclient import TestClient  # noqa: E402

from folivox import config  # noqa: E402
from folivox import voices as catalog  # noqa: E402
from folivox.outbox import Outbox  # noqa: E402
from folivox.pipeline import Cancelled  # noqa: E402
from folivox.providers import ProviderError  # noqa: E402
from folivox.tts import builds, saved, weights  # noqa: E402
from folivox.tts import runtime as tts_runtime  # noqa: E402
from folivox.tts.cloud import generator_class  # noqa: E402
from folivox.ui import outputs, preflight  # noqa: E402
from folivox.ui.app import PREVIEW_CHARS, create_app  # noqa: E402
from folivox.ui.v2 import jobs as v2_jobs  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.168.1.20:8765"
OWNER = {"X-Folivox-Token": TOKEN}
BOOK = ("Tale.txt", ("Chapter 1\n\n" + "Once there was a fox in a quiet village. " * 30).encode())
MAC = builds.Hardware("darwin", "arm64", 64.0, 50.0)
PAID_USD = 0.5  # what the paid engine's estimate says
EN_VOICE = next(v.id for v in catalog.bundled() if v.lang == "en")  # the book is English: no voice_language note
# a second job of the same book needs another plan: the same one while it waits is the one in line (review M17)
OTHER_VOICE = [v.id for v in catalog.bundled() if v.lang == "en"][1]


def until(cond, timeout=5.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.02)


class Renders:
    """The render: notes its options and the chapter outbox folder it would write (None: none), reports ``spend``
    for an online engine, waits for ``go`` (or a cancel), then writes its book's text as chapter 1's audio and its
    output: "m4b" in the file, or a folder with 01.mp3 for MP3 per chapter."""

    def __init__(self):
        self.go, self.seen, self.outboxes, self.spend = threading.Event(), [], [], [0.05, 0.12]
        self.timings: dict | None = None  # reported as the render ends, when set
        self.parts = True  # makes the parts its journal still lacks (a retake's), when it has one
        self.fail: str | None = None  # raised as the render's error, when set

    def __call__(self, book, opts, events):
        self.seen.append(opts)
        box = Outbox.open(None, opts, lambda: (None, None), events)
        self.outboxes.append(box.folder if box is not None else None)
        if opts.tts == "openai":
            for usd in self.spend:
                events.spend(100, usd, opts.max_cost)
        while not self.go.wait(0.02):
            if events.cancelled():
                raise Cancelled()
        if self.fail:
            raise RuntimeError(self.fail)
        journal = opts.resolved_work_dir() / "journal.sqlite"
        if self.parts and journal.exists():
            from folivox.journal import Journal, Take

            j = Journal(opts.resolved_work_dir())
            try:
                for c in j.chunks():
                    if not j.is_done(c.key):
                        j.record(Take(c.key, 5.0, 0.0, c.source, 1, 1.0))
                        j.audio_path(c.key).write_bytes(b"fLaC take")
            finally:
                j.close()
        chapters = opts.resolved_work_dir() / "chapters"
        chapters.mkdir(parents=True, exist_ok=True)
        (chapters / "1.flac").write_text(" ".join(b.text for c in book.chapters(2) for b in c.blocks))
        if opts.mp3:
            opts.output.mkdir(parents=True, exist_ok=True)
            (opts.output / "01.mp3").write_bytes(b"mp3")
        else:
            opts.output.parent.mkdir(parents=True, exist_ok=True)
            opts.output.write_bytes(b"m4b")
        if self.timings is not None:
            events.timings(self.timings)
        return opts.output


def outbox_at(self, folder, *rest):
    """Outbox.__init__ without the render's journal: only where it would write."""
    self.folder = folder


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIVOX_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("FOLIVOX_OUTPUT_DIR", str(tmp_path / "audiobooks"))
    monkeypatch.setenv("FOLIVOX_CHAPTER_OUTBOX", str(tmp_path / "audiobooks" / ".chapters"))
    monkeypatch.setenv(generator_class("openai").key_env, "sk-test")
    monkeypatch.delenv("FOLIVOX_RUNTIME", raising=False)
    monkeypatch.delenv("FOLIVOX_WORK_DIR", raising=False)
    monkeypatch.setattr(builds, "engines_root", lambda: tmp_path / "engines")
    monkeypatch.setattr(builds, "detect_hardware", lambda: MAC)
    monkeypatch.setattr(saved, "_path", lambda: tmp_path / "cloud_voices.json")
    monkeypatch.setattr(weights, "needs_download", lambda *a, **k: False)  # the model is on this computer
    monkeypatch.setattr(Outbox, "__init__", outbox_at)
    real = preflight.studio_env

    def fixed_price(state):
        env = real(state)
        def estimate(book_id, engine, chapters, kind, options):
            est = env.estimate(book_id, engine, chapters, kind, options)
            return replace(est, usd=PAID_USD) if engine == "openai" else est
        return replace(env, estimate=estimate)

    monkeypatch.setattr(preflight, "studio_env", fixed_price)
    config.load.cache_clear()
    s = Studio(tmp_path)
    yield s
    s.close()
    config.load.cache_clear()


class Studio:
    def __init__(self, tmp_path):
        self.tmp_path, self.renders, self.apps = tmp_path, Renders(), []
        self.app, self.owner = self.make()

    def make(self, start=True):
        app = create_app(token=TOKEN, port=8765, data_dir=self.tmp_path / "ui", network=True, render=self.renders)
        if start:
            app.state.ui.queue.start()
        self.apps.append(app)
        return app, TestClient(app, base_url=BASE, follow_redirects=False)

    @property
    def ui(self):
        return self.app.state.ui

    def close(self):
        self.renders.go.set()
        for app in self.apps:
            app.state.ui.queue.stop()

    def guest(self, name="Ann", **fields):
        p, code = self.ui.people.invite(name)
        if fields:
            self.ui.people.update(p.id, **fields)
        c = TestClient(self.app, base_url=BASE, follow_redirects=False)
        assert c.post(f"/join/{code}").status_code == 303
        return c, self.ui.people.get(p.id)

    def book(self, c, headers=None, text=None):
        file = (BOOK[0], text.encode()) if text else BOOK
        r = c.post("/api/v2/books", files={"file": file}, headers=headers or {})
        assert r.status_code == 200, r.text
        return r.json()["book_id"]

    def submit(self, c, headers=None, book=None, **over):
        body = {"book_id": book or self.book(c, headers), "chapters": [1], "engine": "cosyvoice3",
                "voice": EN_VOICE, "kind": "render", "options": {}, "confirm_cost": False, **over}
        return c.post("/api/v2/jobs", json=body, headers=headers or {})

    def queued(self, c, headers=None, **over):
        r = self.submit(c, headers, **over)
        assert r.status_code == 202, r.text
        return r.json()

    def entry(self, c, eid, headers=None):
        r = c.get(f"/api/v2/jobs/{eid}", headers=headers or {})
        assert r.status_code == 200, r.text
        return r.json()

    def state_of(self, c, eid, headers=None):
        return self.entry(c, eid, headers)["state"]

    def busy(self):
        """A render of the owner's is running (and waits for ``go``)."""
        e = self.queued(self.owner, OWNER)
        until(lambda: self.state_of(self.owner, e["id"], OWNER) == "running" and len(self.renders.seen) == 1)
        return e


def paid(**over):
    return {"engine": "openai", "voice": "alloy", "confirm_cost": True, **over}


def test_blocked_plan_is_422_with_problems(studio):
    ann, _ = studio.guest()
    r = studio.submit(ann, chapters=[], voice="")
    assert r.status_code == 422
    assert [p["code"] for p in r.json()["problems"]] == ["no_chapters", "voice_unknown"]
    assert all(set(p) == {"code", "message", "blocking", "fix", "lang", "speaker"} for p in r.json()["problems"])
    assert studio.ui.queue.entries(None) == []


def test_a_job_runs_and_is_reported(studio):
    ann, ann_p = studio.guest()
    e = studio.queued(ann)
    assert e["pid"] == ann_p.id and e["kind"] == "render" and e["label"] == "Tale"
    assert e["person"] == {"id": ann_p.id, "name": "Ann"}
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, e["id"]) == "done")
    got = studio.entry(ann, e["id"])
    assert got["job"]["state"] == "done" and got["job"]["id"] == got["job_id"]
    assert got["position"] is None and got["status"] is None
    assert studio.ui.owners.owner_of("job", got["job_id"]) == ann_p.id
    r = ann.get(f"/api/v2/jobs/{e['id']}/events")
    assert r.status_code == 200 and '"type": "done"' in r.text


def test_waits_for_classic_job(studio):
    owner = studio.owner
    bid = studio.book(owner, OWNER)
    r = owner.post("/api/jobs", headers=OWNER, json={"book_id": bid, "kind": "render", "chapters": [1],
                                                     "voice": EN_VOICE})
    assert r.status_code == 202, r.text
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    a, b = studio.queued(ann), studio.queued(bob)
    time.sleep(0.7)  # longer than the worker's re-check
    first, second = studio.entry(ann, a["id"]), studio.entry(bob, b["id"])
    assert (first["state"], first["position"], first["status"]) == ("waiting", 1, "Next in line")
    assert (second["state"], second["position"], second["status"]) == ("waiting", 2, "2nd in line")
    assert ann.get(f"/api/v2/jobs/{a['id']}/events").status_code == 409  # nothing to follow yet
    studio.renders.go.set()
    until(lambda: studio.state_of(bob, b["id"]) == "done")
    assert studio.state_of(ann, a["id"]) == "done" and len(studio.renders.seen) == 3


def test_restart_keeps_waiting_entries(studio):
    running = studio.busy()
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    waiting = studio.queued(ann, **paid())
    held = studio.ui.ledger.open_reservations()
    assert [(r["pid"], r["usd"]) for r in held] == [(ann_p.id, PAID_USD)]
    studio.ui.ledger.reserve(ann_p, 1.0, "a job lost in a crash")
    studio.app.state.ui.queue.stop()  # the server stops, with the owner's render still running

    studio.app, studio.owner = studio.make(start=False)  # and starts again
    assert [e.id for e in studio.ui.queue.entries(None)] == [running["id"], waiting["id"]]  # the render resumes
    assert studio.ui.ledger.open_reservations() == held  # the crashed job's money is back, the waiting job's held
    studio.renders.go.set()
    studio.ui.queue.start()
    ann = TestClient(studio.app, base_url=BASE, follow_redirects=False, cookies=ann.cookies)
    until(lambda: studio.state_of(ann, waiting["id"]) == "done")
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(0.12)


def test_guest_sees_own_entries_only(studio):
    ann, ann_p = studio.guest()
    bob, _ = studio.guest("Bob")
    a, b = studio.queued(ann), studio.queued(bob)
    assert [e["id"] for e in ann.get("/api/v2/jobs").json()["jobs"]] == [a["id"]]
    assert [e["id"] for e in bob.get("/api/v2/jobs").json()["jobs"]] == [b["id"]]
    every = studio.owner.get("/api/v2/jobs", headers=OWNER).json()["jobs"]
    assert [(e["id"], e["person"]["name"]) for e in every] == [(a["id"], "Ann"), (b["id"], "Bob")]


def test_cannot_cancel_others(studio):
    studio.busy()
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    a = studio.queued(ann)
    r = bob.post(f"/api/v2/jobs/{a['id']}/cancel")
    assert r.status_code == 404 and r.json() == {"error": "Not found"}
    assert studio.state_of(ann, a["id"]) == "waiting"
    assert ann.post(f"/api/v2/jobs/{a['id']}/cancel").json()["state"] == "cancelled"


def test_owner_cancels_anyones_job(studio):
    studio.busy()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    assert studio.owner.post(f"/api/v2/jobs/{a['id']}/cancel", headers=OWNER).json()["state"] == "cancelled"


def test_a_short_book_in_a_language_the_reader_lacks_still_makes(studio, monkeypatch):
    monkeypatch.setattr(preflight, "engine_speaks", lambda engine, lang: False)  # no reader reads this book's language
    ann, _ = studio.guest()
    short = studio.book(ann, text="Chapter 1\n\n" + "Once there was a fox in a quiet village. " * 10)
    r = studio.submit(ann, book=short)
    assert r.status_code == 202, r.text  # a note: Make stays on
    body = {"book_id": short, "chapters": [1], "engine": "cosyvoice3", "voice": EN_VOICE, "kind": "render"}
    got = ann.post("/api/v2/preflight", json=body).json()["problems"]
    assert [(p["code"], p["blocking"]) for p in got] == [("language_unsupported", False)]
    long = studio.book(ann, text="Chapter 1\n\n" + "Once there was a fox in a quiet village. " * 60)
    r = studio.submit(ann, book=long)
    assert r.status_code == 422 and [(p["code"], p["blocking"]) for p in r.json()["problems"]] == [
        ("language_unsupported", True)]


def test_an_ended_entry_can_be_removed_and_a_live_one_cannot(studio):
    running = studio.busy()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    for live in (a["id"], running["id"]):  # waiting, running
        c, h = (ann, {}) if live == a["id"] else (studio.owner, OWNER)
        r = c.delete(f"/api/v2/jobs/{live}", headers=h)
        assert r.status_code == 409 and r.json() == {"error": "Stop it first."}
    assert ann.post(f"/api/v2/jobs/{a['id']}/cancel").json()["state"] == "cancelled"
    r = ann.delete(f"/api/v2/jobs/{a['id']}")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert ann.get("/api/v2/jobs").json()["jobs"] == []
    assert ann.get(f"/api/v2/jobs/{a['id']}").status_code == 404
    assert studio.ui.queue.get(a["id"]) is None


def test_owner_removes_anyones_ended_entry(studio):
    studio.renders.go.set()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    assert studio.owner.delete(f"/api/v2/jobs/{a['id']}", headers=OWNER).status_code == 200
    assert [e["id"] for e in studio.owner.get("/api/v2/queue", headers=OWNER).json()["jobs"]] == []


def test_reservation_settled_with_spend(studio):
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    e = studio.queued(ann, **paid())
    until(lambda: len(studio.renders.seen) == 1)
    opts = studio.renders.seen[0]
    assert (opts.tts, opts.tts_voice, opts.accept_cloud) == ("openai", "alloy", True)
    assert opts.max_cost == pytest.approx(5.0)  # the guest's cap is what they have left
    assert [r["usd"] for r in studio.ui.ledger.open_reservations()] == [PAID_USD]
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, e["id"]) == "done")
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(0.12)  # the last spend the render reported


def test_guest_cap_is_lowered_to_what_is_left(studio):
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    studio.ui.ledger.settle(studio.ui.ledger.reserve(ann_p, 3.0, "earlier"), 3.0)
    studio.queued(ann, **paid(options={"max_cost": 4.0}))
    until(lambda: len(studio.renders.seen) == 1)
    assert studio.renders.seen[0].max_cost == pytest.approx(2.0)


def test_failed_job_settles_what_it_spent(studio):
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    studio.renders.go.set()
    studio.renders.spend = [0.07]
    real = studio.renders.__call__

    def failing(book, opts, events):
        real(book, opts, events)
        raise RuntimeError("the provider refused the request")

    studio.ui.manager._render = failing
    e = studio.queued(ann, **paid())
    until(lambda: studio.state_of(ann, e["id"]) == "error")
    assert studio.entry(ann, e["id"])["error"] is None  # the guest reads the page's words for its cause
    assert studio.entry(studio.owner, e["id"], OWNER)["error"] == "the provider refused the request"
    # one cause for both, which the page words the same for each (review I5)
    assert studio.entry(ann, e["id"])["cause"] == studio.entry(studio.owner, e["id"], OWNER)["cause"] == "failed"
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(0.07)


def test_a_stopped_render_cancelled_before_it_resumes_settles_what_it_spent(studio):
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    first = studio.queued(ann, **paid())
    until(lambda: studio.ui.manager.current and studio.ui.manager.current.events
          and studio.ui.manager.current.events[-1]["type"] == "spend")
    studio.app.state.shutdown()
    studio.app, studio.owner = studio.make(start=False)
    ann = TestClient(studio.app, base_url=BASE, follow_redirects=False, cookies=ann.cookies)
    assert ann.post(f"/api/v2/jobs/{first['id']}/cancel").json()["state"] == "cancelled"
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(0.12)  # its first run's spending, not given back


def test_a_job_whose_owner_cannot_be_written_never_starts(studio, monkeypatch):
    studio.ui.queue.stop()
    ann, _ = studio.guest()
    e = studio.queued(ann)
    real = studio.ui.owners.set

    def full(kind, id_, pid, **meta):
        if kind == "job":
            raise OSError("No space left on device")
        return real(kind, id_, pid, **meta)

    monkeypatch.setattr(studio.ui.owners, "set", full)
    studio.ui.queue.start()
    until(lambda: studio.state_of(ann, e["id"]) == "error")
    assert studio.renders.seen == [] and not studio.ui.manager.busy() and studio.ui.manager.jobs == {}


def test_a_guests_preview_is_no_longer_than_the_studios(studio):
    ann, _ = studio.guest()
    book = studio.book(ann)
    body = {"book_id": book, "chapters": [1], "engine": "cosyvoice3", "voice": EN_VOICE,
            "kind": "preview", "options": {"preview_chars": 10 ** 9}, "confirm_cost": False}
    short = ann.post("/api/v2/preflight", json={**body, "options": {}}).json()["estimate"]
    assert ann.post("/api/v2/preflight", json=body).json()["estimate"] == short
    studio.queued(ann, book=book, kind="preview", options={"preview_chars": 10 ** 9})
    until(lambda: len(studio.renders.seen) == 1)
    assert studio.renders.seen[0].preview == PREVIEW_CHARS
    assert ann.post("/api/v2/preflight", json={**body, "options": {"preview_chars": "lots"}}).status_code == 400


def test_guest_cannot_name_the_owners_kept_online_voice(studio):
    saved.add("openai", "vc-owners-1", "My voice", "design")  # a voice the owner kept from an earlier book
    ann, _ = studio.guest(engines=["openai"], allowance_usd=5.0)
    book = studio.book(ann)
    for voice in ("My voice", "my voice", "vc-owners-1"):
        body = {"book_id": book, "chapters": [1], "engine": "openai", "voice": voice, "kind": "render",
                "options": {}, "confirm_cost": True}
        r = ann.post("/api/v2/preflight", json=body)
        assert [(p["code"], p["message"]) for p in r.json()["problems"]] == [
            ("voice_unusable", preflight.OWNERS_CLOUD_VOICE)], voice
        r = ann.post("/api/v2/jobs", json=body)
        assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["voice_unusable"]
    assert studio.ui.queue.entries(None) == [] and studio.ui.ledger.open_reservations() == []
    assert studio.submit(studio.owner, OWNER, **paid(voice="My voice")).status_code == 202  # the owner's to use


def test_a_kept_online_voice_the_owner_shares_is_the_guests_to_use(studio, monkeypatch):
    """Re-check n1: the owner shares a voice kept in the provider account (its share flag, as for a catalog voice):
    the guest's Make passes, and the render reads that kept voice, not a provider's of the same name."""
    from folivox.ui import capabilities

    saved.add("openai", "vc-owners-1", "Shimmer", "design")  # a voice designed in the account and kept
    monkeypatch.setattr("folivox.tts.cloud.voice_modes_of", lambda cls: ("preset", "design"))  # as a reader that can
    studio.ui.owners.set_meta("voice", capabilities.saved_voice_key("openai", "vc-owners-1"), shared=True)
    ann, _ = studio.guest(engines=["openai"], allowance_usd=5.0)
    book = studio.book(ann)
    r = ann.post("/api/v2/preflight", json={"book_id": book, "kind": "render", "chapters": [1],
                                                   **paid(voice="Shimmer")})
    assert [p["code"] for p in r.json()["problems"]] == [], r.text
    studio.queued(ann, book=book, **paid(voice="Shimmer"))
    until(lambda: len(studio.renders.seen) == 1)
    assert studio.renders.seen[0].tts_mode == "design"  # the kept voice, not the provider's Shimmer


def test_a_guests_online_voice_is_only_ever_the_providers(studio):
    studio.ui.queue.stop()
    ann, _ = studio.guest(engines=["openai"], allowance_usd=5.0)
    studio.queued(ann, **paid(voice="Shimmer"))
    saved.add("openai", "vc-owners-1", "Shimmer", "design")  # kept by the owner while the guest's job waited
    studio.ui.queue.start()
    until(lambda: len(studio.renders.seen) == 1)
    opts = studio.renders.seen[0]
    assert (opts.tts_voice, opts.tts_mode) == ("Shimmer", "preset")  # never the owner's designed voice


@pytest.mark.parametrize("runtime", ["pytorch", "native"])
def test_guest_never_starts_a_model_download(studio, monkeypatch, runtime):
    monkeypatch.setenv("FOLIVOX_RUNTIME", runtime)
    monkeypatch.setattr(weights, "needs_download", lambda *a, **k: True)

    def native_missing():
        raise ProviderError("The native runtime was requested but it is not installed.")

    monkeypatch.setattr(tts_runtime, "require_ready", native_missing)
    ann, _ = studio.guest()
    r = studio.submit(ann)
    assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["engine_not_installed"]
    assert studio.ui.queue.entries(None) == []
    assert studio.submit(studio.owner, OWNER).status_code == 202  # the owner's render downloads it, as it did


def test_over_allowance_is_refused(studio):
    ann, _ = studio.guest(engines=["openai"], allowance_usd=0.2)
    r = studio.submit(ann, **paid())
    assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["over_allowance"]
    assert studio.ui.ledger.open_reservations() == []


def test_make_while_the_same_plan_waits_is_the_one_in_line(studio):
    """Review M17 (roadmap bug 6, the server half): only the page stopped a second Make of the same plan, so two tabs
    queued and paid for it twice. The server gives back the one in line."""
    studio.busy()
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    bid = studio.book(ann)
    first = studio.queued(ann, book=bid, **paid())
    again = studio.submit(ann, book=bid, **paid(chapters=[1]))
    assert again.status_code == 200 and again.json()["id"] == first["id"]
    assert len(studio.ui.queue.entries(ann_p.id)) == 1
    assert studio.ui.ledger.left(ann_p) == pytest.approx(5.0 - PAID_USD)  # paid for once
    other = studio.queued(ann, book=bid, **paid(chapters=[1], kind="preview"))  # another kind is another job
    assert other["id"] != first["id"]
    assert ann.post(f"/api/v2/jobs/{first['id']}/cancel").json()["state"] == "cancelled"
    after = studio.queued(ann, book=bid, **paid())  # once it ended, Make makes it again
    assert after["id"] != first["id"]


def test_a_spent_allowance_stops_a_paid_reader_in_me_as_in_the_pick(studio):
    """Review M16: /me called a paid reader ready with nothing left, while the reader pick didn't run it. One rule."""
    ann, _ = studio.guest(engines=["openai", "cosyvoice3"], allowance_usd=0.0)
    readers = {e["name"]: e for e in ann.get("/api/v2/me").json()["engines"]}
    assert (readers["openai"]["ready"], readers["openai"]["why"]) == (False, preflight.ALLOWANCE_SPENT)
    assert readers["cosyvoice3"]["ready"] is True
    owner = {e["name"]: e for e in studio.owner.get("/api/v2/me", headers=OWNER).json()["engines"]}
    assert owner["openai"]["ready"] is True  # the owner has no allowance to spend


def test_cancel_before_start_releases(studio):
    studio.busy()
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    e = studio.queued(ann, **paid())
    assert studio.ui.ledger.left(ann_p) == pytest.approx(5.0 - PAID_USD)
    assert ann.post(f"/api/v2/jobs/{e['id']}/cancel").json()["state"] == "cancelled"
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.left(ann_p) == pytest.approx(5.0)


def test_guest_without_delivery_writes_under_guests_and_no_outbox(studio):
    ann, ann_p = studio.guest()
    studio.queued(ann)
    until(lambda: len(studio.renders.seen) == 1)
    opts = studio.renders.seen[0]
    assert opts.output == studio.tmp_path / "audiobooks" / "guests" / ann_p.id / "Tale.m4b"
    assert studio.renders.outboxes == [None]


def test_guest_with_delivery_renders_as_owner(studio):
    studio.renders.go.set()
    ann, _ = studio.guest(deliver_abs=True)
    a = studio.queued(ann)
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    o = studio.queued(studio.owner, OWNER)
    until(lambda: studio.state_of(studio.owner, o["id"], OWNER) == "done")
    guest, owner = studio.renders.seen
    books = studio.tmp_path / "audiobooks"
    assert owner.output == books / "Tale.m4b"  # the owner's naming is today's
    assert guest.output == books / "Tale (Ann).m4b"  # beside it, never in its place
    assert studio.renders.outboxes == [books / ".chapters" / "Tale (Ann)", books / ".chapters" / "Tale"]


ANNS_TALE = "Ann's own tale, about a fox who lived in a quiet village by the river."  # long enough to read as English


@pytest.mark.parametrize("deliver", [False, True])
def test_people_never_share_a_work_dir(studio, monkeypatch, deliver):
    work = studio.tmp_path / "work"
    monkeypatch.setenv("FOLIVOX_WORK_DIR", str(work))  # as in the image
    studio.renders.go.set()
    ann, ann_p = studio.guest(deliver_abs=deliver)
    o = studio.queued(studio.owner, OWNER, book=studio.book(studio.owner, OWNER, "The owner's tale."))
    until(lambda: studio.state_of(studio.owner, o["id"], OWNER) == "done")
    a = studio.queued(ann, book=studio.book(ann, text=ANNS_TALE))  # another book, the same file name
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    owner, guest = studio.renders.seen
    assert owner.resolved_work_dir() == work / "Tale.folivox"
    assert guest.resolved_work_dir().parent == work / "guests" / ann_p.id
    assert ann.get(f"/api/v2/jobs/{a['id']}/chapters/1").text == ANNS_TALE
    job = studio.entry(studio.owner, o["id"], OWNER)["job_id"]
    assert studio.owner.get(f"/api/jobs/{job}/chapters/1", headers=OWNER).text == "The owner's tale."


def test_a_render_stopped_by_shutdown_resumes_first(studio):
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    first = studio.queued(ann, **paid())
    until(lambda: len(studio.renders.seen) == 1)
    until(lambda: studio.ui.manager.current.events and studio.ui.manager.current.events[-1]["type"] == "spend")
    second = studio.queued(ann, **paid(voice="echo"))
    held = studio.ui.ledger.open_reservations()
    assert len(held) == 2
    studio.app.state.shutdown()
    assert studio.ui.ledger.open_reservations() == held  # nothing settled yet: the render goes on at the next start

    studio.app, studio.owner = studio.make(start=False)
    assert [(e.id, e.state) for e in studio.ui.queue.entries(None)] == [(first["id"], "waiting"),
                                                                        (second["id"], "waiting")]
    assert studio.ui.ledger.open_reservations() == held  # the next start reaps neither
    studio.renders.spend = [0.03]
    studio.renders.go.set()
    studio.ui.queue.start()
    ann = TestClient(studio.app, base_url=BASE, follow_redirects=False, cookies=ann.cookies)
    until(lambda: studio.state_of(ann, second["id"]) == "done")
    assert studio.state_of(ann, first["id"]) == "done"
    # the resumed run may spend what is left, less what its first run spent
    assert studio.renders.seen[1].max_cost == pytest.approx(5.0 - 2 * PAID_USD + PAID_USD - 0.12)
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(0.12 + 0.03 + 0.03)  # both runs of the first, the second


def test_try_again_resubmits_an_ended_entrys_plan(studio):
    studio.busy()
    ann, ann_p = studio.guest()
    a = studio.queued(ann, options={"mp3": True})
    r = ann.post(f"/api/v2/jobs/{a['id']}/again")
    assert r.status_code == 409 and r.json() == {"error": "Stop it first."}
    assert ann.post(f"/api/v2/jobs/{a['id']}/cancel").json()["state"] == "cancelled"
    r = ann.post(f"/api/v2/jobs/{a['id']}/again")
    assert r.status_code == 202, r.text
    again = r.json()
    assert again["id"] != a["id"] and (again["state"], again["pid"], again["kind"]) == ("waiting", ann_p.id, "render")
    assert (again["book_id"], again["label"], again["mp3"]) == (a["book_id"], a["label"], True)
    # the plan a page checks before it asks again: what was asked, without the studio's own render settings
    assert a["plan"] == again["plan"] == {"chapters": [1], "engine": "cosyvoice3", "voice": EN_VOICE,
                                          "options": {"mp3": True}, "voices": "one"}
    assert studio.ui.owners.owner_of("job", again["id"]) == ann_p.id
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, again["id"]) == "done")
    assert studio.renders.seen[-1].mp3 is True  # the same plan, options and all
    assert studio.state_of(ann, a["id"]) == "cancelled"  # the old entry stays until it is removed


def test_try_again_is_checked_and_paid_for_like_a_new_job(studio):
    studio.ui.queue.stop()
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=0.8)
    a = studio.queued(ann, **paid())
    assert ann.post(f"/api/v2/jobs/{a['id']}/cancel").json()["state"] == "cancelled"
    assert studio.ui.ledger.open_reservations() == []
    # consent to spend is per action: the first job's tick is not this one's
    for body in (None, {}, {"confirm_cost": False}):
        r = ann.post(f"/api/v2/jobs/{a['id']}/again", json=body)
        assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["cost_unconfirmed"], body
    assert studio.ui.queue.entries(ann_p.id) == [studio.ui.queue.get(a["id"])]
    assert studio.ui.ledger.open_reservations() == []
    r = ann.post(f"/api/v2/jobs/{a['id']}/again", json={"confirm_cost": True})
    assert r.status_code == 202, r.text
    assert [h["usd"] for h in studio.ui.ledger.open_reservations()] == [PAID_USD]  # held again, as a new job is
    ann.post(f"/api/v2/jobs/{r.json()['id']}/cancel")
    studio.ui.ledger.settle(studio.ui.ledger.reserve(ann_p, 0.5, "elsewhere"), 0.5)
    r = ann.post(f"/api/v2/jobs/{a['id']}/again", json={"confirm_cost": True})
    assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["over_allowance"]
    assert studio.ui.ledger.open_reservations() == []


def test_each_entry_downloads_its_own_audio(studio):
    studio.renders.go.set()
    ann, _ = studio.guest()
    book = studio.book(ann)
    m4b = studio.queued(ann, book=book)
    until(lambda: studio.state_of(ann, m4b["id"]) == "done")
    mp3 = studio.queued(ann, book=book, options={"mp3": True})
    until(lambda: studio.state_of(ann, mp3["id"]) == "done")
    assert (studio.entry(ann, m4b["id"])["mp3"], studio.entry(ann, mp3["id"])["mp3"]) == (False, True)
    r = ann.get(f"/api/v2/jobs/{m4b['id']}/download")
    assert r.status_code == 200 and r.content == b"m4b" and r.headers["content-type"] == "audio/mp4"
    assert 'filename="Tale.m4b"' in r.headers["content-disposition"]
    r = ann.get(f"/api/v2/jobs/{mp3['id']}/download")  # the book's own audio is the newer one; this is the first's
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "Tale.zip" in r.headers["content-disposition"]
    assert zipfile.ZipFile(io.BytesIO(r.content)).namelist() == ["01.mp3"]


def test_an_entry_downloads_nothing_before_it_is_done(studio):
    studio.busy()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    r = ann.get(f"/api/v2/jobs/{a['id']}/download")
    assert r.status_code == 409 and r.json() == {"error": "Not ready yet."}
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    out = studio.renders.seen[-1].output
    out.unlink()  # gone from the disk since
    assert ann.get(f"/api/v2/jobs/{a['id']}/download").status_code == 404


JOB_ROUTES = [("GET", ""), ("DELETE", ""), ("GET", "/events"), ("POST", "/cancel"), ("GET", "/chapters/1"),
              ("POST", "/again"), ("GET", "/download")]


@pytest.mark.parametrize("method,suffix", JOB_ROUTES)
def test_route_matrix_hides_other_peoples_jobs(studio, method, suffix):
    studio.renders.go.set()
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    theirs, owners = studio.queued(bob)["id"], studio.queued(studio.owner, OWNER)["id"]
    own = studio.queued(ann)["id"]
    until(lambda: studio.state_of(ann, own) == "done")
    for eid in (theirs, owners, "nope"):
        r = ann.request(method, f"/api/v2/jobs/{eid}{suffix}")
        assert r.status_code == 404 and r.json() == {"error": "Not found"}, (eid, r.text)
    r = ann.request(method, f"/api/v2/jobs/{own}{suffix}")
    assert r.status_code == (202 if suffix == "/again" else 200), r.text


def test_a_guest_uses_a_shared_owner_voice_until_it_is_unshared(studio, monkeypatch, tmp_path):
    import numpy as np
    import soundfile as sf

    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    wav = tmp_path / "v.wav"
    sf.write(str(wav), (0.3 * np.sin(np.arange(24000 * 5) / 9)).astype("float32"), 24000)
    v = catalog.add("narrator", wav, "Once there was a fox.", name="Narrator", gender="f", lang="en")
    studio.ui.owners.set("voice", v.id, "owner", origin="recorded")
    studio.busy()
    ann, _ = studio.guest()
    r = studio.submit(ann, voice=v.id)
    assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["voice_unknown"]
    assert studio.owner.patch(f"/api/v2/voices/{v.id}", json={"shared": True}, headers=OWNER).status_code == 200
    book = studio.book(ann)
    first = studio.queued(ann, book=book, voice=v.id)
    p = ann.post("/api/v2/preflight", json={"book_id": book, "chapters": [1], "engine": "cosyvoice3", "voice": v.id,
                                            "kind": "preview", "options": {}})
    assert p.status_code == 200 and not [x for x in p.json()["problems"] if x["blocking"]], p.text
    waiting = studio.queued(ann, book=book, voice=v.id, kind="preview")
    assert ann.post(f"/api/v2/jobs/{first['id']}/cancel").json()["state"] == "cancelled"
    assert studio.owner.patch(f"/api/v2/voices/{v.id}", json={"shared": False}, headers=OWNER).status_code == 200
    r = ann.post(f"/api/v2/jobs/{first['id']}/again")
    assert r.status_code == 422 and [x["code"] for x in r.json()["problems"]] == ["voice_unknown"]
    r = studio.submit(ann, book=book, voice=v.id)
    assert r.status_code == 422 and [x["code"] for x in r.json()["problems"]] == ["voice_unknown"]
    r = ann.post("/api/v2/preflight", json={"book_id": book, "chapters": [1], "engine": "cosyvoice3", "voice": v.id,
                                            "kind": "render", "options": {}})
    assert [x["code"] for x in r.json()["problems"]] == ["voice_unknown"]
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, waiting["id"]) == "done")  # what was queued finishes


def restarted(studio, *clients):
    """The server stops and starts again on the same data, once every ended entry's output record is on disk; each
    client keeps its cookies."""
    saved = lambda: json.loads((studio.ui.data_dir / "queue.json").read_text(encoding="utf-8")).get("ended", [])
    until(lambda: all("output" in e["payload"] for e in saved() if e["state"] == "done"))
    studio.app.state.ui.queue.stop()
    studio.app, studio.owner = studio.make()
    return [TestClient(studio.app, base_url=BASE, follow_redirects=False, cookies=c.cookies) for c in clients]


def test_a_finished_audiobook_is_there_after_a_restart_until_removed(studio, monkeypatch):
    monkeypatch.setattr(v2_jobs, "MISSING_TTL", 0.0)
    studio.renders.go.set()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    (ann,) = restarted(studio, ann)
    listed = ann.get("/api/v2/jobs").json()["jobs"]
    assert [(e["id"], e["state"], e["missing"], e["plan"]["voice"]) for e in listed] == [
        (a["id"], "done", False, EN_VOICE)]
    r = ann.get(f"/api/v2/jobs/{a['id']}/download")
    assert r.status_code == 200 and r.content == b"m4b"
    studio.renders.seen[-1].output.unlink()
    assert studio.entry(ann, a["id"])["missing"] is True
    assert ann.get(f"/api/v2/jobs/{a['id']}/download").status_code == 404
    assert ann.delete(f"/api/v2/jobs/{a['id']}").status_code == 200
    (ann,) = restarted(studio, ann)
    assert ann.get("/api/v2/jobs").json()["jobs"] == []


def test_a_finished_audiobook_moved_by_another_tool_is_found_after_a_restart(studio, monkeypatch, tmp_path):
    moved = tmp_path / "shelf"
    moved.mkdir()
    monkeypatch.setenv(outputs.MOVED_ENV, str(moved))
    monkeypatch.setattr(v2_jobs, "MISSING_TTL", 0.0)
    studio.renders.go.set()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    (ann,) = restarted(studio, ann)
    os.replace(studio.renders.seen[-1].output, moved / "Tale - Ann.m4b")  # a rename keeps the mtime
    assert studio.entry(ann, a["id"])["missing"] is False
    assert ann.get(f"/api/v2/jobs/{a['id']}/download").content == b"m4b"


def test_the_owner_sees_where_a_jobs_time_went_and_a_guest_does_not(studio):
    studio.renders.timings = {"v": 1, "wall": 0.5, "stages": {"synth": 0.3}, "idle": 0.2, "started": time.time()}
    ann, _ = studio.guest()
    studio.busy()  # the owner's render holds the GPU: the guest's waits in line
    a = studio.queued(ann)
    time.sleep(0.3)
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    seen = studio.entry(studio.owner, a["id"], OWNER)
    t = seen["timings"]
    assert t["stages"] == {"synth": 0.3} and t["wall"] == 0.5 and "started" not in t
    assert 0.3 <= t["queue"] < 5  # waited in line behind the owner's render
    assert seen["job"]["timings"] == t
    mine = studio.entry(ann, a["id"])
    assert "timings" not in mine and "timings" not in mine["job"]
    assert '"timings"' not in ann.get(f"/api/v2/jobs/{a['id']}/events").text
    (owner,) = restarted(studio, studio.owner)
    assert studio.entry(owner, a["id"], OWNER)["timings"] == t  # kept on the entry: the job is gone


def test_the_file_check_is_asked_once_per_entry_while_it_is_fresh(studio, monkeypatch):
    calls, real = [], outputs.locate
    monkeypatch.setattr(outputs, "locate", lambda rec, moved=(): calls.append(rec["path"]) or real(rec, moved))
    studio.renders.go.set()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    until(lambda: studio.state_of(ann, a["id"]) == "done")  # the first done answer asks once
    for _ in range(3):
        ann.get("/api/v2/jobs")
    assert len(calls) == 1


def test_a_chapter_being_written_does_not_break_the_chapter_route(studio):
    studio.renders.go.set()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    (studio.renders.seen[-1].resolved_work_dir() / "chapters" / "002.tmp.flac").write_bytes(b"partial")
    assert ann.get(f"/api/v2/jobs/{a['id']}/chapters/1").status_code == 200
    assert ann.get(f"/api/v2/jobs/{a['id']}/chapters/2").status_code == 404


def test_a_finished_render_is_not_called_missing_before_its_output_is_recorded(studio):
    studio.renders.go.set()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    entry = studio.ui.queue.get(a["id"])
    until(lambda: "output" in entry.payload)  # no poll yet, so nothing is cached
    job = studio.ui.manager.jobs[entry.job_id]
    rec, result = entry.payload.pop("output"), job.result
    job.result = None  # done, and nothing recorded yet
    assert studio.entry(ann, a["id"])["missing"] is True
    entry.payload["output"] = rec
    job.result = result  # the record arrives: the next poll must not repeat the earlier answer
    assert studio.entry(ann, a["id"])["missing"] is False


def test_an_ended_render_whose_money_never_settled_holds_nothing_after_a_restart(studio, monkeypatch):
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    studio.renders.spend = []  # the run reported no spend

    def full_disk(rid, usd):
        raise OSError("No space left on device")

    monkeypatch.setattr(studio.ui.ledger, "settle", full_disk)
    studio.renders.go.set()
    e = studio.queued(ann, **paid())
    until(lambda: studio.state_of(ann, e["id"]) == "done")
    assert [r["usd"] for r in studio.ui.ledger.open_reservations()] == [PAID_USD]
    assert studio.ui.ledger.left(ann_p) == pytest.approx(4.5)
    restarted(studio)
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.left(ann_p) == pytest.approx(5.0)
    assert studio.ui.queue.get(e["id"]).state == "done"  # the book itself is kept


def test_an_ended_render_left_unsettled_is_charged_what_it_recorded_at_the_next_start(studio, monkeypatch):
    ann, ann_p = studio.guest(engines=["openai"], allowance_usd=5.0)
    monkeypatch.setattr(studio.ui.ledger, "settle", lambda rid, usd: (_ for _ in ()).throw(OSError("disk full")))
    studio.renders.go.set()
    e = studio.queued(ann, **paid())
    until(lambda: studio.state_of(ann, e["id"]) == "done")
    assert studio.ui.ledger.open_reservations() != []
    restarted(studio)
    assert studio.ui.ledger.open_reservations() == []
    assert studio.ui.ledger.spent(ann_p) == pytest.approx(0.12)  # what the run spent, not the hold
    assert studio.ui.ledger.left(ann_p) == pytest.approx(5.0 - 0.12)


def test_a_finished_renders_output_record_is_written_under_the_queue_lock(studio):
    lock, seen = studio.ui.queue._lock, []

    class Watched(dict):
        def __setitem__(self, key, value):
            seen.append((key, lock.locked()))
            super().__setitem__(key, value)

        def update(self, *args, **kw):
            seen.extend((key, lock.locked()) for key in dict(*args, **kw))
            super().update(*args, **kw)

    ann, _ = studio.guest()
    a = studio.queued(ann)
    entry = studio.ui.queue.get(a["id"])
    entry.payload = Watched(entry.payload)
    studio.renders.go.set()
    until(lambda: "output" in entry.payload)
    assert ("output", True) in seen and ("output", False) not in seen


def test_the_file_check_runs_off_the_event_loop(studio, monkeypatch):
    import asyncio

    loops, real = [], outputs.locate

    def locate(rec, moved=()):
        try:
            asyncio.get_running_loop()
            loops.append("event loop")
        except RuntimeError:
            loops.append("worker")
        return real(rec, moved)

    monkeypatch.setattr(outputs, "locate", locate)
    monkeypatch.setattr(v2_jobs, "MISSING_TTL", 0.0)
    studio.renders.go.set()
    ann, _ = studio.guest()
    a = studio.queued(ann)
    until(lambda: "output" in studio.ui.queue.get(a["id"]).payload)
    loops.clear()
    ann.get("/api/v2/jobs")
    ann.get(f"/api/v2/jobs/{a['id']}")
    studio.owner.get("/api/v2/queue", headers=OWNER)
    assert loops and set(loops) == {"worker"}


def test_revoking_a_guest_forgets_their_finished_renders_but_keeps_the_files(studio):
    ann, ann_p = studio.guest()
    bob, _ = studio.guest("Bob")
    studio.renders.go.set()
    a, b = studio.queued(ann), studio.queued(bob)
    until(lambda: studio.state_of(ann, a["id"]) == "done" and studio.state_of(bob, b["id"]) == "done")
    until(lambda: "output" in studio.ui.queue.get(a["id"]).payload)
    made = studio.ui.queue.get(a["id"]).payload["output"]["path"]
    studio.renders.go.clear()
    live = studio.queued(ann)  # waiting behind nothing: it starts, and waits for go
    assert studio.owner.delete(f"/api/v2/people/{ann_p.id}", headers=OWNER).status_code == 200
    studio.renders.go.set()
    until(lambda: studio.ui.queue.get(live["id"]) is None)
    assert [e.id for e in studio.ui.queue.entries(None)] == [b["id"]]
    saved = json.loads((studio.ui.data_dir / "queue.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in saved["ended"]] == [b["id"]] and saved["waiting"] == saved["running"] == []
    assert os.path.exists(made)  # forgetting never deletes the audio


def test_the_phoneme_checks_flags_are_listed_after_a_restart(studio):
    """A render's flags live in its journal; its queue entry keeps the work folder, so Words to check still lists the
    places to listen to, and plays them, once the studio has restarted and forgotten the job."""
    from folivox.journal import Journal, Take
    from folivox.qa.phonemes import Flag
    from folivox.text.chunk import Chunk

    studio.renders.go.set()
    ann, _ = studio.guest()
    text = "Chapter 1\n\n" + "Once there was a fox in a quiet village. " * 20 + "And we came to Golgotha. " * 3
    bid = studio.book(ann, text=text)
    a = studio.queued(ann, book=bid)
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    j = Journal(studio.renders.seen[-1].resolved_work_dir())
    j.set_plan([("One", [Chunk(0, "And we came to Golgotha.", "And we came to Golgotha.", 0.3, "p")])], "v", "s")
    key = j.chunks()[0].key
    j.audio_path(key).write_bytes(b"flac")
    j.record(Take(key, 1.0, 0.0, "and we came to golgotha", 1, 1.0))
    j.flag_words(key, [Flag("Golgotha", "Golgotha", -1.6, 0.6, 1.2)])
    j.close()

    def flagged(c):
        rows = c.get(f"/api/v2/books/{bid}/words").json()["words"]
        return [(r["word"], [(x["chapter"], x["fragment"], x["key"]) for x in r.get("listen", [])]) for r in rows
                if r.get("listen")]

    assert flagged(ann) == [("Golgotha", [(1, 1, key)])]
    saved = lambda: json.loads((studio.ui.data_dir / "queue.json").read_text(encoding="utf-8")).get("ended", [])
    until(lambda: all("work_dir" in e["payload"] for e in saved()))
    (ann,) = restarted(studio, ann)
    assert studio.ui.manager.jobs == {}  # the job is forgotten
    assert flagged(ann) == [("Golgotha", [(1, 1, key)])]
    r = ann.get(f"/api/v2/books/{bid}/words/takes/{key}")
    assert r.status_code == 200 and r.content == b"flac"
    other, _ = studio.guest("Bob")
    assert other.get(f"/api/v2/books/{bid}/words/takes/{key}").status_code == 404  # not Bob's book
    assert ann.get(f"/api/v2/books/{bid}/words/takes/0123456789abcdef").status_code == 404


# -- Wave 2: truer queue words, and the owner's kept-ready reader -------------------------------------------------

def test_the_next_entry_is_marked_prestarted(studio, monkeypatch):
    from folivox.ui.app import look_ahead

    first = studio.busy()
    nxt = studio.queued(studio.owner, OWNER, voice=OTHER_VOICE)
    assert studio.entry(studio.owner, nxt["id"], OWNER)["prestarted"] is False
    asked = []
    monkeypatch.setattr(studio.ui.lane, "lookahead", lambda opts: asked.append(opts) or "started")
    assert look_ahead(studio.ui) == "started" and asked[0] is not None  # the waiting render's options
    assert studio.entry(studio.owner, nxt["id"], OWNER)["prestarted"] is True
    assert studio.entry(studio.owner, first["id"], OWNER)["prestarted"] is False
    studio.renders.go.set()
    until(lambda: studio.state_of(studio.owner, nxt["id"], OWNER) == "done")
    assert studio.entry(studio.owner, nxt["id"], OWNER)["prestarted"] is False  # it started


def test_a_reader_that_could_not_start_ahead_is_not_called_ready(studio, monkeypatch):
    from folivox.ui.app import look_ahead

    studio.busy()
    nxt = studio.queued(studio.owner, OWNER, voice=OTHER_VOICE)
    monkeypatch.setattr(studio.ui.lane, "lookahead", lambda opts: "wait")
    look_ahead(studio.ui)
    assert studio.entry(studio.owner, nxt["id"], OWNER)["prestarted"] is False


def test_finishing_when_progress_reaches_the_total(studio):
    e = studio.busy()
    job = studio.ui.manager.jobs[studio.entry(studio.owner, e["id"], OWNER)["job_id"]]
    job.total_chars, job.done_chars = 1000, 400
    assert studio.entry(studio.owner, e["id"], OWNER)["finishing"] is False
    job.done_chars = 1000
    assert studio.entry(studio.owner, e["id"], OWNER)["finishing"] is True
    studio.renders.go.set()
    until(lambda: studio.state_of(studio.owner, e["id"], OWNER) == "done")
    assert studio.entry(studio.owner, e["id"], OWNER)["finishing"] is False


def test_guests_get_403_on_warm_routes(studio, monkeypatch):
    from folivox.ui import warm

    freed = []
    monkeypatch.setattr(warm, "kept", lambda: [{"engine": "cosyvoice3", "label": "CosyVoice 3", "frees_in_s": 540}])
    monkeypatch.setattr(warm, "free_all", lambda: freed.append(1) or 1)
    ann, _ = studio.guest()
    assert ann.get("/api/v2/warm").status_code == 403
    assert ann.post("/api/v2/warm/free").status_code == 403
    assert freed == []
    r = studio.owner.get("/api/v2/warm", headers=OWNER)
    assert r.status_code == 200
    assert r.json() == {"kept": [{"engine": "cosyvoice3", "label": "CosyVoice 3", "frees_in_s": 540}]}
    r = studio.owner.post("/api/v2/warm/free", headers=OWNER)
    assert r.status_code == 200 and r.json() == {"freed": 1} and freed == [1]


def test_free_it_now_ends_starting_soon(studio, monkeypatch):
    """Review M11: the pre-started reader is freed, so the next entry no longer says Starting soon."""
    from folivox.ui import warm
    from folivox.ui.app import look_ahead

    monkeypatch.setattr(warm, "free_all", lambda: 1)
    studio.busy()
    nxt = studio.queued(studio.owner, OWNER, voice=OTHER_VOICE)
    monkeypatch.setattr(studio.ui.lane, "lookahead", lambda opts: "started")
    look_ahead(studio.ui)
    assert studio.entry(studio.owner, nxt["id"], OWNER)["prestarted"] is True
    assert studio.owner.post("/api/v2/warm/free", headers=OWNER).status_code == 200
    assert studio.entry(studio.owner, nxt["id"], OWNER)["prestarted"] is False
    studio.renders.go.set()


def test_a_render_uses_the_books_saved_split_and_language(studio):
    ann, _ = studio.guest()
    bid = studio.book(ann)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1, "lang": "de"}).status_code == 200
    e = studio.queued(ann, book=bid, options={"depth": 3})
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, e["id"]) == "done")
    assert (studio.renders.seen[-1].depth, studio.renders.seen[-1].lang) == (1, "de")


PARTS_TEXT = ("PART ONE\n\nCHAPTER 1\n\nOnce there was a fox who lived by the river and watched the boats.\n\n"
              "CHAPTER 2\n\nThe fox went to the town and saw the market and its people.\n\n"
              "PART TWO\n\nCHAPTER 3\n\nAt the end the fox came home again and slept.\n")


def write_cast(studio, bid, lines):
    """The book's markup as a markup run leaves it (at split 2): each of ``lines``, (chapter 0-based, speaker id, name,
    voice), gives that speaker the first word of the chapter."""
    from folivox import markup as mk

    book = studio.ui.book(bid)["book"]
    m = mk.Markup(depth=2)
    for ch, sid, name, voice in lines:
        if m.speaker(sid) is None:
            m.ensure_speaker(sid, name)
            m.speaker(sid).voice = voice
        m.assign(ch, 0, 0, 4, sid)
    mk.stamp(m, book.chapters(2))
    f = studio.ui.data_dir / "markup" / f"{bid}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    m.save(f)


def cast_book(studio, c, voice=EN_VOICE, headers=None, text=None):
    """A book whose markup gives speaker 1, Anna, a voice and a line in its first chapter."""
    bid = studio.book(c, headers, text)
    write_cast(studio, bid, [(0, 1, "Anna", voice)])
    return bid


def test_one_voice_and_several_voices_are_two_jobs(studio):
    """Review Focus 1: a one-voice and a several-voice Make of one book wait as two jobs, never merged as one."""
    studio.busy()
    ann, _ = studio.guest()
    bid = cast_book(studio, ann)
    one = studio.queued(ann, book=bid)
    cast = studio.submit(ann, book=bid, voices="cast")
    assert cast.status_code == 202, cast.text
    assert (one["plan"]["voices"], cast.json()["plan"]["voices"]) == ("one", "cast")
    again = studio.submit(ann, book=bid, voices="cast")  # the same cast Make while it waits: the one in line
    assert again.status_code == 200 and again.json()["id"] == cast.json()["id"]


def test_the_saved_setting_decides_a_make(studio):
    studio.busy()
    ann, _ = studio.guest()
    bid = cast_book(studio, ann)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"voices": "cast"}).status_code == 200
    e = studio.queued(ann, book=bid)
    assert e["plan"]["voices"] == "cast"
    assert studio.ui.queue.get(e["id"]).payload["options"]["use_markup"] is True


def test_try_again_keeps_several_voices(studio):
    """Review Focus 2: Try again makes the job as it was made, its cast with it, whatever the book says now."""
    studio.busy()
    ann, _ = studio.guest()
    bid = cast_book(studio, ann)
    a = studio.queued(ann, book=bid, voices="cast")
    assert ann.post(f"/api/v2/jobs/{a['id']}/cancel").json()["state"] == "cancelled"
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"voices": "one"}).status_code == 200
    r = ann.post(f"/api/v2/jobs/{a['id']}/again")
    assert r.status_code == 202, r.text
    assert r.json()["plan"]["voices"] == "cast"
    assert studio.ui.queue.get(r.json()["id"]).payload["options"]["use_markup"] is True


def test_a_cast_make_needs_a_cast(studio):
    studio.busy()
    ann, _ = studio.guest()
    r = studio.submit(ann, voices="cast")
    assert r.status_code == 422 and [p["code"] for p in r.json()["problems"]] == ["no_cast"], r.text
    assert r.json()["problems"][0]["fix"] == "open_cast"


def read_cast(studio):
    """{character: voice} of the markup the last render read."""
    from folivox import markup as mk

    return {sp.name: sp.voice for sp in mk.Markup.load(studio.renders.seen[-1].markup).speakers if sp.id}


def made_now(studio, c, **over):
    e = studio.queued(c, **over)
    studio.renders.go.set()
    until(lambda: studio.state_of(c, e["id"]) == "done")
    studio.renders.go.clear()
    return e


def test_a_speaker_voice_the_guest_cant_use_is_never_read(studio, monkeypatch, tmp_path):
    """Review Focus 3, with owner decision 6: a speaker's voice the guest can't use (the owner's, unshared) warns before
    the click, naming the character, and the render reads them in the narrator's voice; shared, it reads in theirs."""
    import numpy as np
    import soundfile as sf

    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    wav = tmp_path / "v.wav"
    sf.write(str(wav), (0.3 * np.sin(np.arange(24000 * 5) / 9)).astype("float32"), 24000)
    v = catalog.add("narrator", wav, "Once there was a fox.", name="Narrator", gender="f", lang="en")
    studio.ui.owners.set("voice", v.id, "owner", origin="recorded")
    ann, _ = studio.guest()
    bid = cast_book(studio, ann, voice=v.id)
    r = ann.post("/api/v2/preflight", json={"book_id": bid, "chapters": [1], "engine": "cosyvoice3",
                                            "voice": EN_VOICE, "kind": "render", "options": {}, "voices": "cast"})
    assert [(p["code"], p["message"], p["blocking"]) for p in r.json()["problems"]] == [
        ("cast_voice", "Anna's voice isn't available. The narrator reads Anna instead.", False)]
    made_now(studio, ann, book=bid, voices="cast")
    assert read_cast(studio) == {"Anna": ""}  # "": the narrator's voice
    assert studio.owner.patch(f"/api/v2/voices/{v.id}", json={"shared": True}, headers=OWNER).status_code == 200
    made_now(studio, ann, book=bid, voices="cast", voice=OTHER_VOICE)
    assert read_cast(studio) == {"Anna": v.id}


def test_the_cast_copy_goes_with_its_entry_and_its_book(studio):
    """Re-check n2: the copy of the cast a render read is deleted when its entry is forgotten, and when its book is
    removed: a guest's character names never outlive either."""
    ann, _ = studio.guest()
    bid = cast_book(studio, ann)
    first = made_now(studio, ann, book=bid, voices="cast")
    copy = studio.renders.seen[-1].markup
    assert copy.is_file() and copy.parent.name == "markup-cast"
    assert ann.delete(f"/api/v2/jobs/{first['id']}").status_code == 200
    assert not copy.exists()
    made_now(studio, ann, book=bid, voices="cast", voice=OTHER_VOICE)
    copy = studio.renders.seen[-1].markup
    assert copy.is_file()
    assert ann.delete(f"/api/v2/books/{bid}").status_code == 200
    assert not copy.exists()


def test_a_cast_make_whose_markup_cant_be_read_fails_and_never_reads_one_voice(studio):
    """Re-check n3: the cast removed or spoiled after the click fails the render with the one failure wording."""
    studio.busy()
    ann, _ = studio.guest()
    bid = cast_book(studio, ann)
    e = studio.queued(ann, book=bid, voices="cast")
    (studio.ui.data_dir / "markup" / f"{bid}.json").write_text("{not json")
    seen = len(studio.renders.seen)
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, e["id"]) == "error")
    assert len(studio.renders.seen) == seen  # nothing was read in one voice
    assert studio.entry(ann, e["id"])["cause"] == "failed"


def test_everyone_else_reads_who_has_no_voice_it_can_use(studio):
    """Owner decision 7: the characters without a voice of their own, and those whose voice can't be read, are read by
    Everyone else's voice; a book with none set reads them in the narrator's."""
    from folivox.ui import book_settings

    ann, _ = studio.guest()
    bid = studio.book(ann, text=PARTS_TEXT)
    write_cast(studio, bid, [(0, 1, "Anna", ""), (1, 2, "Bob", "a-voice-that-is-gone"), (2, 3, "Cleo", EN_VOICE)])
    made_now(studio, ann, book=bid, chapters=[1, 2, 3], voices="cast")
    assert read_cast(studio) == {"Anna": "", "Bob": "", "Cleo": EN_VOICE}
    book_settings.save(studio.ui.data_dir, bid, book_settings.BookSettings(everyone_else=OTHER_VOICE))
    made_now(studio, ann, book=bid, chapters=[1, 2, 3], voices="cast", voice=OTHER_VOICE)
    assert read_cast(studio) == {"Anna": OTHER_VOICE, "Bob": OTHER_VOICE, "Cleo": EN_VOICE}


def test_a_cast_make_is_checked_on_the_chosen_chapters_only(studio):
    """Review M1: who speaks, and in what voice, is read from the chapters being made, never the whole book."""
    ann, _ = studio.guest()
    bid = studio.book(ann, text=PARTS_TEXT)  # three chapters at split 2
    write_cast(studio, bid, [(0, 1, "Anna", EN_VOICE), (1, 2, "Bob", "a-voice-that-is-gone")])

    def found(chapters):
        r = ann.post("/api/v2/preflight", json={"book_id": bid, "chapters": chapters, "engine": "cosyvoice3",
                                                "voice": EN_VOICE, "kind": "render", "options": {}, "voices": "cast"})
        assert r.status_code == 200, r.text
        return [(p["code"], p["message"]) for p in r.json()["problems"]]

    assert found([1]) == []  # Bob's voice is gone, but Bob speaks in chapter 2 only
    assert found([2]) == [("cast_voice", "Bob's voice isn't available. The narrator reads Bob instead.")]
    assert found([3]) == [("no_cast", preflight.NO_CAST_SPEECH)]  # narration only: no one to find (review N2)
    assert found([1, 3]) == []  # chapter 3 is narration only: there is no one to find in it (review N2)


SPOKEN_TEXT = ("CHAPTER 1\n\n\"Come here,\" said Anna by the river.\n\n"
               "CHAPTER 2\n\n\"Not yet,\" said Bob from the boat.\n\n"
               "CHAPTER 3\n\nAt the end the fox came home again and slept.\n")


def test_only_a_chapter_with_speech_is_flagged_as_not_marked_yet(studio):
    """Review N2: a narration-only chapter is never offered to mark, so Make doesn't flag it either; an unmarked
    chapter with speech still is."""
    ann, _ = studio.guest()
    bid = studio.book(ann, text=SPOKEN_TEXT)
    write_cast(studio, bid, [(0, 1, "Anna", EN_VOICE)])

    def found(chapters):
        r = ann.post("/api/v2/preflight", json={"book_id": bid, "chapters": chapters, "engine": "cosyvoice3",
                                                "voice": EN_VOICE, "kind": "render", "options": {}, "voices": "cast"})
        assert r.status_code == 200, r.text
        return [(p["code"], p["message"]) for p in r.json()["problems"]]

    assert found([1, 3]) == []
    assert found([1, 2, 3]) == [("cast_unmarked", "1 of the chosen chapters isn't marked yet: the narrator reads it.")]


def test_the_cast_is_read_at_the_saved_split(studio):
    from folivox.ui import book_settings

    ann, _ = studio.guest()
    bid = cast_book(studio, ann, text=PARTS_TEXT)

    def notes():
        r = ann.post("/api/v2/preflight", json={"book_id": bid, "chapters": [1], "engine": "cosyvoice3",
                                                "voice": EN_VOICE, "kind": "render", "options": {}, "voices": "cast"})
        assert r.status_code == 200, r.text
        return [(p["code"], p["message"]) for p in r.json()["problems"]]

    assert notes() == []
    book_settings.save(studio.ui.data_dir, bid, book_settings.BookSettings(depth=1))  # Part One holds chapter 1 now
    assert notes() == [("no_cast", preflight.NO_CAST_STALE)]  # its marking was made on chapter 1 alone


@pytest.mark.parametrize("kind", ["render", "preview"])
def test_a_cast_make_reads_the_cast_and_one_voice_does_not(studio, kind):
    """The render path already passes the markup when use_markup is on (build_options): these pin it for the queue."""
    ann, _ = studio.guest()
    bid = cast_book(studio, ann)
    made_now(studio, ann, book=bid, voices="cast", kind=kind)
    assert read_cast(studio) == {"Anna": EN_VOICE}  # the cast, as this render reads it
    made_now(studio, ann, book=bid, voices="one", kind=kind)
    markup = studio.renders.seen[-1].markup  # the languages alone (build_options' language_markup), never the cast
    assert markup is None or markup.parent.name == "markup-lang"


def test_try_again_reproduces_the_job_as_it_was_made(studio):
    """Review N1: Try again makes the job again with its own split and chapters, whatever the book's split is now:
    Part one, chosen at the coarse split, stays Part one, never chapters 1 and 2 of a finer split, nor more text."""
    studio.busy()
    ann, _ = studio.guest()
    bid = studio.book(ann, text=PARTS_TEXT)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).status_code == 200
    a = studio.queued(ann, book=bid, chapters=[1])
    assert ann.post(f"/api/v2/jobs/{a['id']}/cancel").json()["state"] == "cancelled"
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 2}).status_code == 200
    r = ann.post(f"/api/v2/jobs/{a['id']}/again")
    assert r.status_code == 202, r.text
    assert r.json()["plan"]["chapters"] == [1]
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, r.json()["id"]) == "done")
    assert studio.renders.seen[-1].depth == 1


def test_the_chosen_chapters_carry_to_another_split_saying_when_they_grow():
    from folivox.book import Block, BlockKind, Book, Section
    from folivox.ui import book_settings

    p = BlockKind.PARAGRAPH
    one = Section("Part One", children=[Section("Chapter 1", [Block(p, "The fox lived by the river.")]),
                                        Section("Chapter 2", [Block(p, "The fox went to the town.")])])
    book = Book(title="T", lang="en", sections=[one, Section("Part Two", [Block(p, "The fox came home.")])])
    assert [len(book.chapters(d)) for d in (1, 2)] == [2, 3]
    assert book_settings.carried(book, [2], 2, 1) == ([1], True)  # chapter 2 alone is now inside Part One
    assert book_settings.carried(book, [1, 2], 2, 1) == ([1], False)
    assert book_settings.carried(book, [3], 2, 1) == ([2], False)
    assert book_settings.carried(book, [1], 1, 2) == ([1, 2], False)
    assert book_settings.carried(book, [3], 2, 2) == ([3], False)


def test_the_preflight_checks_at_the_saved_split(studio, monkeypatch):
    seen = []
    real = preflight.check

    def check(plan, env):
        seen.append(plan.options.get("depth"))
        return real(plan, env)

    monkeypatch.setattr(preflight, "check", check)
    ann, _ = studio.guest()
    bid = studio.book(ann)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).status_code == 200
    body = {"book_id": bid, "chapters": [1], "engine": "cosyvoice3", "voice": EN_VOICE, "kind": "render",
            "options": {"depth": 3}}
    assert ann.post("/api/v2/preflight", json=body).status_code == 200
    assert seen == [1]


def test_remove_is_refused_while_its_book_is_being_made(studio):
    studio.busy()  # the owner's render holds the line: the guest's waits
    ann, _ = studio.guest()
    bid = studio.book(ann)
    e = studio.queued(ann, book=bid)
    assert studio.state_of(ann, e["id"]) == "waiting"
    r = ann.delete(f"/api/v2/books/{bid}")
    assert r.status_code == 409 and r.json() == {"error": "This book is being made into an audiobook. Stop it first."}
    assert ann.post(f"/api/v2/jobs/{e['id']}/cancel").status_code == 200
    assert ann.delete(f"/api/v2/books/{bid}").status_code == 200


def test_an_audiobook_outlives_its_book(studio):
    ann, _ = studio.guest()
    bid = studio.book(ann)
    e = studio.queued(ann, book=bid)
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, e["id"]) == "done")
    assert ann.delete(f"/api/v2/books/{bid}").status_code == 200
    assert e["id"] in {j["id"] for j in ann.get("/api/v2/jobs").json()["jobs"]}
    got = ann.get(f"/api/v2/jobs/{e['id']}/download")
    assert got.status_code == 200 and got.content == b"m4b"


# ---- owner render controls: takes, qa_level, max_chars and tts_model are the owner's ------------------------------
OWNER_ONLY_BODY = {"takes": 10, "qa_level": "high", "max_chars": 2000, "tts_model": "tts-1-hd"}


def test_a_guests_owner_options_are_dropped(studio):
    ann, _ = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    local = studio.queued(ann, options=dict(OWNER_ONLY_BODY))
    online = studio.queued(ann, **paid(options=dict(OWNER_ONLY_BODY)))
    for e in (local, online):
        options = studio.ui.queue.get(e["id"]).payload["options"]
        assert not set(options) & set(OWNER_ONLY_BODY), options
    until(lambda: len(studio.renders.seen) == 1)
    opts = studio.renders.seen[0]
    assert (opts.max_takes, opts.qa_level, opts.max_chars) == (3, "standard", None)


def test_the_owner_sends_max_chars_takes_and_strictness_to_the_render(studio):
    studio.queued(studio.owner, OWNER, options={"max_chars": 120, "takes": 5, "qa_level": "high"})
    until(lambda: len(studio.renders.seen) == 1)
    opts = studio.renders.seen[0]
    assert (opts.max_chars, opts.max_takes, opts.qa_level) == (120, 5, "high")


def test_the_owner_picks_an_online_model(studio):
    studio.queued(studio.owner, OWNER, **paid(options={"tts_model": "tts-1-hd"}))
    until(lambda: len(studio.renders.seen) == 1)
    assert studio.renders.seen[0].tts_model == "tts-1-hd"


@pytest.mark.parametrize("options, said", [
    ({"takes": 0}, "takes must be a whole number from 1 to 10"),
    ({"takes": 11}, "takes must be a whole number from 1 to 10"),
    ({"takes": "3"}, "takes must be a whole number from 1 to 10"),
    ({"takes": True}, "takes must be a whole number from 1 to 10"),
    ({"qa_level": "max"}, "qa_level must be low, standard or high"),
    ({"max_chars": 49}, "max_chars must be a whole number from 50 to 10000"),
    ({"max_chars": 10001}, "max_chars must be a whole number from 50 to 10000"),
    ({"max_chars": 300.5}, "max_chars must be a whole number from 50 to 10000"),
    ({"tts_model": 5}, "tts_model must be a model's id"),
])
def test_owner_option_bounds(studio, options, said):
    bid = studio.book(studio.owner, OWNER)
    body = {"book_id": bid, "chapters": [1], "engine": "cosyvoice3", "voice": EN_VOICE, "kind": "render",
            "options": options}
    r = studio.owner.post("/api/v2/preflight", json=body, headers=OWNER)
    assert r.status_code == 400 and r.json()["error"] == said


def test_saved_checks_go_into_the_owners_plan(studio):
    bid = studio.book(studio.owner, OWNER)
    r = studio.owner.put(f"/api/v2/books/{bid}/settings", json={"takes": 6, "qa_level": "low"}, headers=OWNER)
    assert r.status_code == 200, r.text
    e = studio.queued(studio.owner, OWNER, book=bid, options={"takes": 2})
    assert studio.ui.queue.get(e["id"]).payload["options"]["takes"] == 6
    assert studio.ui.queue.get(e["id"]).payload["options"]["qa_level"] == "low"
    until(lambda: len(studio.renders.seen) == 1)
    assert (studio.renders.seen[0].max_takes, studio.renders.seen[0].qa_level) == (6, "low")


def test_try_again_keeps_the_jobs_own_checks(studio):
    bid = studio.book(studio.owner, OWNER)
    studio.owner.put(f"/api/v2/books/{bid}/settings", json={"takes": 6, "qa_level": "high"}, headers=OWNER)
    first = studio.queued(studio.owner, OWNER, book=bid)
    assert (studio.ui.queue.get(first["id"]).payload["options"]["takes"], 6) == (6, 6)  # the book's, in the job
    studio.renders.go.set()
    until(lambda: studio.state_of(studio.owner, first["id"], OWNER) == "done")
    studio.owner.put(f"/api/v2/books/{bid}/settings", json={"takes": 2, "qa_level": None}, headers=OWNER)
    r = studio.owner.post(f"/api/v2/jobs/{first['id']}/again", headers=OWNER)
    assert r.status_code == 202, r.text
    options = studio.ui.queue.get(r.json()["id"]).payload["options"]
    assert (options["takes"], options["qa_level"]) == (6, "high")  # the job's own, not the book's new ones


# ---- owner render controls: the owner's events stream can carry the log alone ------------------------------------
def sse(text: str) -> list[tuple[int, dict]]:
    """(id, event) for each message of an event stream."""
    out, ident = [], None
    for line in text.splitlines():
        if line.startswith("id: "):
            ident = int(line[4:])
        elif line.startswith("data: "):
            out.append((ident, json.loads(line[6:])))
    return out


def test_the_owners_log_stream_carries_only_log_lines(studio):
    e = studio.busy()
    job = studio.ui.manager.jobs[studio.entry(studio.owner, e["id"], OWNER)["job_id"]]
    base = len(job.events)
    for i in range(10):
        job.emit("stage", name="synth", detail=f"Step {i}")
    for i in range(2000):
        job.emit("progress", chars=10, done_chars=i, total_chars=2000)
    job.emit("download", name="model", done=5, total=10)
    job.emit("download", name="model", done=10, total=10)
    job.emit("warning", message="A take read its expression tag aloud ([laughs])")
    studio.renders.go.set()
    until(lambda: studio.state_of(studio.owner, e["id"], OWNER) == "done")
    log = sse(studio.owner.get(f"/api/v2/jobs/{e['id']}/events?log=1", headers=OWNER).text)
    types = [ev["type"] for _, ev in log]
    assert not {"progress", "fragment", "step", "layout", "spend", "timings"} & set(types)
    mine = [(i, ev) for i, ev in log if i >= base]
    assert [ev["detail"] for _, ev in mine if ev["type"] == "stage"][:10] == [f"Step {i}" for i in range(10)]
    assert mine[0][0] == base  # the classic ids, skipped events counted
    assert [ev["done"] for _, ev in mine if ev["type"] == "download"] == [10]
    assert [(i, ev["type"]) for i, ev in mine[10:12]] == [(base + 2011, "download"), (base + 2012, "warning")]
    assert types[-1] == "done"
    full = sse(studio.owner.get(f"/api/v2/jobs/{e['id']}/events", headers=OWNER).text)
    assert sum(ev["type"] == "progress" for _, ev in full) >= 2000 and any(ev["type"] == "warning" for _, ev in full)


def test_a_guests_log_flag_is_ignored(studio):
    ann, _ = studio.guest()
    a = studio.queued(ann)
    until(lambda: studio.state_of(ann, a["id"]) == "running")
    job = studio.ui.manager.jobs[studio.entry(ann, a["id"])["job_id"]]
    job.emit("warning", message="Pronunciations: a note for the owner")
    job.emit("progress", chars=10, done_chars=5, total_chars=10)
    studio.renders.go.set()
    until(lambda: studio.state_of(ann, a["id"]) == "done")
    plain_stream = ann.get(f"/api/v2/jobs/{a['id']}/events").text
    assert ann.get(f"/api/v2/jobs/{a['id']}/events?log=1").text == plain_stream
    assert '"warning"' not in plain_stream and '"progress"' in plain_stream


def test_saved_reading_aids_go_into_a_guests_plan(studio):
    ann, _ = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    bid = studio.book(ann)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"stress": "all"}).status_code == 200
    local = studio.queued(ann, book=bid)
    assert studio.ui.queue.get(local["id"]).payload["options"]["stress"] == "all"
    until(lambda: len(studio.renders.seen) == 1)
    assert studio.renders.seen[0].stress == "all"


def test_reading_aids_are_dropped_for_an_online_reader(studio):
    ann, _ = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    bid = studio.book(ann)
    ann.put(f"/api/v2/books/{bid}/settings", json={"stress": "all"})
    local = studio.queued(ann, book=bid)
    assert studio.ui.queue.get(local["id"]).payload["options"]["stress"] == "all"  # a local reader reads them
    online = studio.queued(ann, book=bid, **paid())
    assert "stress" not in studio.ui.queue.get(online["id"]).payload["options"]


def test_a_remake_leaves_the_books_saved_reader_voice_and_speed(studio):
    """Re-makes keep the book's values: Try again uses the plan the audiobook was made with, and changes nothing the
    book has saved."""
    ann, _ = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    bid = studio.book(ann)
    saved = {"engine": "cosyvoice3", "voice": EN_VOICE, "speed": 1.1}
    assert ann.put(f"/api/v2/books/{bid}/settings", json=saved).status_code == 200
    studio.busy()
    a = studio.queued(ann, book=bid, options={"speed": 1.1})
    assert ann.post(f"/api/v2/jobs/{a['id']}/cancel").json()["state"] == "cancelled"
    now = {"engine": "openai", "voice": "alloy", "speed": 0.8}  # the book changed since it was made
    assert ann.put(f"/api/v2/books/{bid}/settings", json=now).status_code == 200
    again = ann.post(f"/api/v2/jobs/{a['id']}/again").json()
    assert again["plan"]["options"] == {"speed": 1.1} and again["plan"]["voice"] == EN_VOICE
    assert again["plan"]["engine"] == "cosyvoice3"
    got = ann.get(f"/api/v2/books/{bid}").json()
    assert {k: got[k] for k in now} == now  # and the re-make changed nothing saved
    studio.renders.go.set()


def test_a_local_readers_longest_fragment_stops_at_its_limit(studio):
    """The pipeline caps an online reader at its provider's limit; a local reader's is checked here (review L2)."""
    r = studio.submit(studio.owner, OWNER, options={"max_chars": 601})
    words = "max_chars must be a whole number from 50 to 600 for a reader on this computer"
    assert r.status_code == 400 and r.json() == {"error": words}
    assert studio.submit(studio.owner, OWNER, options={"max_chars": 600}).status_code == 202
    assert studio.submit(studio.owner, OWNER, **paid(options={"max_chars": 2000})).status_code == 202
