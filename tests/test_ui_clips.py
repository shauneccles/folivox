"""Clips on /api/v2: a word spoken on its own, a guest's limits, and what a paid clip costs."""
from __future__ import annotations

import string
import threading
import time
from dataclasses import replace

import numpy as np
import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
import test_ui_v2_jobs as jobs  # noqa: E402
from test_ui_v2_jobs import EN_VOICE, OWNER, studio, until  # noqa: E402, F401
from test_ui_words import MYSTERY, lecture, row  # noqa: E402

from folivox import voices as catalog  # noqa: E402
from folivox.tts import native  # noqa: E402
from folivox.ui import capabilities, cliplane, preflight, v2_routes, words, words_routes  # noqa: E402


class Synth:
    """The injected reader: a 0.4 s tone at 24 kHz, 0.002 USD for a paid reader. It can be held, or made to fail."""

    def __init__(self):
        self.gate, self.started, self.seen, self.fail, self.cost = threading.Event(), threading.Event(), [], None, 0.002
        self.engines = []  # the reader each request asked for
        self.gate.set()

    def __call__(self, req, text):
        self.seen.append((req.word, req.say, text.text))
        self.engines.append(req.opts.tts)
        self.started.set()
        if not self.gate.wait(10):
            raise RuntimeError("the test never released the reader")
        if self.fail is not None:
            raise self.fail
        t = np.arange(int(0.4 * 24000)) / 24000
        tone = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        return tone, 24000, (self.cost if req.opts.tts == "openai" else 0.0)

    def hold(self):
        self.gate.clear()
        self.started.clear()


@pytest.fixture
def synth():
    return Synth()


@pytest.fixture
def clips(studio, synth, monkeypatch):  # noqa: F811 — the jobs studio, whose app is made with the injected reader
    real = jobs.create_app
    monkeypatch.setattr(jobs, "create_app", lambda **kw: real(**kw, services={"clips": synth}))
    studio.app, studio.owner = studio.make()
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 5.0)
    return studio


def post(c, bid, word="Zarathustra", say=None, engine="cosyvoice3", voice=EN_VOICE, headers=None):
    return c.post("/api/v2/clips", json={"book_id": bid, "word": word, "say": say, "engine": engine, "voice": voice},
                  headers=headers or {})


def paid_guest(s, name="Ann", usd=5.0):
    return s.guest(name, engines=["cosyvoice3", "openai"], allowance_usd=usd)


def letters(n):
    """n different words that are only letters."""
    return ["Zed" + a + b for a in string.ascii_lowercase for b in string.ascii_lowercase][:n]


def test_a_guest_hears_a_word_and_it_is_marked_heard(clips):
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    assert row(ann, bid, "Zarathustra")["heard"] is False
    r = post(ann, bid)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["state"] == "done" and got["cached"] is False and got["url"] == f"/api/v2/clips/{got['clip_id']}/audio"
    audio = ann.get(got["url"])
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/flac"
    assert audio.headers["cache-control"] == "private, max-age=86400" and audio.content[:4] == b"fLaC"
    assert row(ann, bid, "Zarathustra")["heard"] is True
    again = post(ann, bid).json()
    assert again["state"] == "done" and again["cached"] is True


def test_a_guest_hears_no_s2_clip_before_accepting_its_terms(clips, monkeypatch):
    real = preflight.studio_env
    monkeypatch.setattr(preflight, "studio_env", lambda state: replace(  # S2 set up here
        real(state), installed=lambda e: True, weights_ready=lambda e: True, licence_accepted=lambda e: True))
    ann, _ = clips.guest(engines=["cosyvoice3", "fish-s2"])
    bid = clips.book(ann, text=lecture(MYSTERY))
    r = post(ann, bid, engine="fish-s2")
    assert r.status_code == 412 and r.json()["error"] == preflight.TERMS_NEEDED


def test_a_clip_with_say_it_like_is_not_marked_heard(clips, synth):
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    assert post(ann, bid, say="Zarathoostra").status_code == 200
    assert synth.seen[0][1] == "Zarathoostra"
    assert row(ann, bid, "Zarathustra")["heard"] is False


def test_a_slow_clip_answers_202_with_why_then_finishes(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    bid = clips.book(ann)
    synth.hold()
    r = post(ann, bid)
    assert r.status_code == 202, r.text
    got = r.json()
    assert got["state"] in ("waiting", "making") and set(got["wait"]) == {"reason", "seconds"}
    synth.gate.set()
    until(lambda: ann.get(f"/api/v2/clips/{got['clip_id']}").json()["state"] == "done")
    done = ann.get(f"/api/v2/clips/{got['clip_id']}").json()
    assert done["url"] == f"/api/v2/clips/{got['clip_id']}/audio" and "wait" not in done


def test_the_audio_is_not_ready_before_the_clip_is_done(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    synth.hold()
    cid = post(ann, clips.book(ann)).json()["clip_id"]
    r = ann.get(f"/api/v2/clips/{cid}/audio")
    assert r.status_code == 409 and r.json() == {"error": v2_routes.NOT_READY}
    synth.gate.set()


def a_use(clips, bid, word="Zarathustra"):
    from folivox.text.uses import uses

    found, _ = uses(clips.app.state.ui.book(bid)["book"], word)
    return found[0]


def test_a_sentence_of_the_book_is_said_with_the_respelling_and_cached(clips, synth):
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    use = a_use(clips, bid)
    body = {"book_id": bid, "word": "Zarathustra", "say": "zar-uh-thoo-struh", "use": use.id, "engine": "cosyvoice3",
            "voice": EN_VOICE}
    r = ann.post("/api/v2/clips", json=body)
    assert r.status_code == 200, r.text
    assert synth.seen[-1][2] == use.text.replace("Zarathustra", "Zar-uh-thoo-struh")
    assert ann.post("/api/v2/clips", json=body).json()["cached"] is True
    assert row(ann, bid, "Zarathustra")["heard"] is False


def test_a_sentence_id_that_does_not_name_a_sentence_with_the_word_is_refused(clips, synth):
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    real = a_use(clips, bid).id
    golgotha = a_use(clips, bid, "Golgotha").id
    for word, use in (("Zarathustra", golgotha), ("Golgotha", real), ("Zarathustra", "c0.b0.999999"),
                      ("Zarathustra", "c99.b0.0"), ("Zarathustra", "the whole book"), ("Zarathustra", 7)):
        r = ann.post("/api/v2/clips", json={"book_id": bid, "word": word, "use": use, "engine": "cosyvoice3",
                                             "voice": EN_VOICE})
        assert r.status_code in (400, 404), (word, use, r.text)
    assert synth.seen == []


def test_with_no_sentence_to_play_in_the_word_is_said_in_a_short_one(clips, synth):
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    r = ann.post("/api/v2/clips", json={"book_id": bid, "word": "Zarathustra", "say": "zar-uh-thoo-struh", "use": "say",
                                         "engine": "cosyvoice3", "voice": EN_VOICE})
    assert r.status_code == 200, r.text
    assert synth.seen[-1][2] == "Say it: Zar-uh-thoo-struh."


def test_a_word_set_by_sound_alone_plays_by_its_sound(clips, synth):
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    r = ann.post("/api/v2/clips", json={"book_id": bid, "word": "Zarathustra", "say": None,
                                         "phonemes": "Z AE2 R AH0 TH UW1 S T R AH0", "engine": "cosyvoice3",
                                         "voice": EN_VOICE})
    assert r.status_code == 200, r.text
    assert synth.seen[-1][2].startswith("[Z][AE2][R]")


def test_a_pick_by_ear_is_said_with_its_phonemes(clips, synth):
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    r = ann.post("/api/v2/clips", json={"book_id": bid, "word": "Zarathustra", "say": "zar-uh-thoo-struh",
                                         "phonemes": "Z AE2 R AH0 TH UW1 S T R AH0", "engine": "cosyvoice3",
                                         "voice": EN_VOICE})
    assert r.status_code == 200, r.text
    assert synth.seen[-1][2].startswith("[Z][AE2][R][AH0][TH][UW1][S][T][R][AH0]")


def test_clips_asked_ahead_leave_the_one_pressed_alone(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    synth.hold()
    post(ann, bid, word="Lucifer")  # being made
    assert synth.started.wait(5)
    pressed = post(ann, bid, word="Golgotha").json()["clip_id"]  # waits behind it
    early = ann.post("/api/v2/clips", json={"book_id": bid, "word": "Zarathustra", "use": a_use(clips, bid).id,
                                             "ahead": True, "engine": "cosyvoice3", "voice": EN_VOICE}).json()
    assert ann.get(f"/api/v2/clips/{pressed}").json()["state"] == "waiting"
    synth.gate.set()
    until(lambda: ann.get(f"/api/v2/clips/{early['clip_id']}").json()["state"] == "done")
    assert ann.get(f"/api/v2/clips/{pressed}").json()["state"] == "done"


def ahead(c, bid, use, say=None, word="Zarathustra"):
    return c.post("/api/v2/clips", json={"book_id": bid, "word": word, "say": say, "use": use, "ahead": True,
                                         "engine": "cosyvoice3", "voice": EN_VOICE})


def test_a_clip_asked_ahead_is_answered_at_once(clips, synth):
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    synth.hold()
    began = time.monotonic()
    r = ahead(ann, bid, a_use(clips, bid).id)
    assert r.status_code == 202 and time.monotonic() - began < words_routes.INLINE_WAIT / 3  # no thread held for it
    assert r.json()["state"] in ("waiting", "making")
    synth.gate.set()
    until(lambda: ann.get(f"/api/v2/clips/{r.json()['clip_id']}").json()["state"] == "done")


def test_clips_asked_ahead_count_only_when_they_are_played(clips, synth, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(words_routes, "clock", lambda: now[0])
    names = letters(60)
    for who, say, mine, plays in (("Ann", None, names[:30], True), ("Bob", "zar-uh-thoo-struh", names[30:], False)):
        g, _ = clips.guest(who)
        bid = clips.book(g, text=lecture(MYSTERY))
        cid = ahead(g, bid, a_use(clips, bid).id, say=say).json()["clip_id"]
        until(lambda g=g, cid=cid: g.get(f"/api/v2/clips/{cid}").json()["state"] == "done")
        for w in mine[:29]:
            assert post(g, bid, w).status_code == 200
        if plays:
            for _ in range(2):  # played twice, counted once
                assert g.get(f"/api/v2/clips/{cid}/audio").status_code == 200
        assert post(g, bid, mine[29]).status_code == (429 if plays else 200), who


def test_no_more_is_asked_ahead_than_a_sheets_batch_or_past_twenty_clips(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    use = a_use(clips, bid).id
    synth.hold()
    post(ann, bid, word="Lucifer")
    assert synth.started.wait(5)
    batch = [ahead(ann, bid, use, say=f"zar-uh-{s}") for s in ("thoo", "thoh", "thuh")]
    assert all(r.status_code == 202 for r in batch)
    r = ahead(ann, bid, use, say="zar-uh-thee")
    assert r.status_code == 200 and r.json() == {"clip_id": "", "state": "skipped"}  # quietly, nothing made
    synth.gate.set()
    for r in batch:
        until(lambda r=r: ann.get(f"/api/v2/clips/{r.json()['clip_id']}").json()["state"] == "done")
    for w in letters(19):
        assert post(ann, bid, w).status_code == 200  # 20 used with Lucifer
    seen = len(synth.seen)
    assert ahead(ann, bid, use, say="zar-uh-thay").json() == {"clip_id": "", "state": "skipped"}
    assert len(synth.seen) == seen and post(ann, bid, "Zedzz").status_code == 200  # pressed clips keep their room


def say_of(i):
    return f"zar-uh-t{letters(60)[i][3:].lower()}"


def test_clips_asked_ahead_and_never_played_stop_at_twenty(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "clock", lambda: 1000.0)
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    use = a_use(clips, bid).id
    asked = []
    for i in range(30):  # each made and waited for, never played
        r = ahead(ann, bid, use, say=say_of(i)).json()
        asked.append(r["state"])
        if r["clip_id"]:
            until(lambda cid=r["clip_id"]: ann.get(f"/api/v2/clips/{cid}").json()["state"] == "done")
    assert asked.index("skipped") == words_routes.AHEAD_STOP and set(asked[words_routes.AHEAD_STOP:]) == {"skipped"}
    assert len(synth.seen) == words_routes.AHEAD_STOP


def test_a_clip_asked_ahead_and_played_from_the_cache_counts(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "clock", lambda: 1000.0)
    ann, _ = clips.guest()
    bob, _ = clips.guest("Bob")
    bid = clips.book(ann, text=lecture(MYSTERY))
    use = a_use(clips, bid).id
    refused = None
    for i in range(40):  # ask ahead, let it be made, press the same sentence (a cache hit) and play that
        r = ahead(ann, bid, use, say=say_of(i)).json()
        if r["clip_id"]:
            until(lambda cid=r["clip_id"]: ann.get(f"/api/v2/clips/{cid}").json()["state"] == "done")
        p = ann.post("/api/v2/clips", json={"book_id": bid, "word": "Zarathustra", "say": say_of(i), "use": use,
                                             "engine": "cosyvoice3", "voice": EN_VOICE})
        if p.status_code == 429:
            refused = i
            break
        assert ann.get(p.json()["url"]).status_code == 200
    assert refused == words_routes.RATE  # the 31st press
    # someone else's clip, cached, played by Bob: Bob never asked for it to be made, so it never counts for him
    bid_b = clips.book(bob, text=lecture(MYSTERY))
    for i in range(words_routes.RATE):
        p = bob.post("/api/v2/clips", json={"book_id": bid_b, "word": "Zarathustra", "say": say_of(i),
                                             "use": a_use(clips, bid_b).id, "engine": "cosyvoice3", "voice": EN_VOICE})
        assert p.status_code == 200 and p.json()["cached"] is True
        assert bob.get(p.json()["url"]).status_code == 200
    assert post(bob, bid_b, "Zedzz").status_code == 200


def test_a_clip_asked_ahead_counts_toward_twenty_while_it_is_made(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "clock", lambda: 1000.0)
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    use = a_use(clips, bid).id
    for w in letters(words_routes.AHEAD_STOP - 1):
        assert post(ann, bid, w).status_code == 200
    synth.hold()
    first = ahead(ann, bid, use, say="zar-uh-thoo")
    assert first.status_code == 202 and synth.started.wait(5)
    assert ahead(ann, bid, use, say="zar-uh-thoh").json()["state"] == "skipped"  # filed when asked, not when made
    synth.gate.set()


def test_a_clip_asked_ahead_that_joins_a_pressed_one_counts_once(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "clock", lambda: 1000.0)
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    use = a_use(clips, bid).id
    synth.hold()
    pressed = ann.post("/api/v2/clips", json={"book_id": bid, "word": "Zarathustra", "say": "zar-uh-thoo", "use": use,
                                               "engine": "cosyvoice3", "voice": EN_VOICE}).json()
    assert synth.started.wait(5)
    joined = ahead(ann, bid, use, say="zar-uh-thoo").json()  # the sheet reopened while its press is made
    assert joined["clip_id"] == pressed["clip_id"]
    synth.gate.set()
    until(lambda: ann.get(f"/api/v2/clips/{pressed['clip_id']}").json()["state"] == "done")
    assert ann.get(f"/api/v2/clips/{pressed['clip_id']}/audio").status_code == 200
    names = letters(words_routes.RATE)
    for w in names[:words_routes.RATE - 1]:  # the press counted once, at its start
        assert post(ann, bid, w).status_code == 200, w
    assert post(ann, bid, names[-1]).status_code == 429


def test_a_press_on_a_sentence_asked_ahead_joins_it(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    bid = clips.book(ann, text=lecture(MYSTERY))
    use = a_use(clips, bid).id
    synth.hold()
    early = ahead(ann, bid, use).json()
    assert synth.started.wait(5)
    pressed = ann.post("/api/v2/clips", json={"book_id": bid, "word": "Zarathustra", "say": None, "use": use,
                                               "engine": "cosyvoice3", "voice": EN_VOICE})
    assert pressed.json()["clip_id"] == early["clip_id"]
    synth.gate.set()
    until(lambda: ann.get(f"/api/v2/clips/{early['clip_id']}").json()["state"] == "done")
    assert len(synth.seen) == 1


CLIP_ROUTES = [("GET", ""), ("DELETE", ""), ("GET", "/audio")]  # for the 404 matrix of test_ui_v2_routes


def test_a_clip_is_its_askers(clips):
    ann, _ = clips.guest()
    bob, _ = clips.guest("Bob")
    cid = post(ann, clips.book(ann)).json()["clip_id"]
    for method, suffix in CLIP_ROUTES:
        assert bob.request(method, f"/api/v2/clips/{cid}{suffix}").status_code == 404
    assert clips.owner.get(f"/api/v2/clips/{cid}", headers=OWNER).status_code == 200
    assert clips.owner.get(f"/api/v2/clips/{cid}/audio", headers=OWNER).status_code == 200
    assert clips.owner.delete(f"/api/v2/clips/{cid}", headers=OWNER).status_code == 200
    assert ann.get("/api/v2/clips/nothing").status_code == 404


def test_thirty_clips_in_ten_minutes_then_429(clips, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(words_routes, "clock", lambda: now[0])
    ann, _ = clips.guest()
    bid = clips.book(ann)
    names = letters(32)
    for w in names[:30]:
        assert post(ann, bid, w).status_code == 200
    r = post(ann, bid, names[30])
    assert r.status_code == 429 and r.headers["retry-after"] == "600"
    assert r.json() == {"error": "That's a lot of clips. Try again in 10 minutes."}  # the real wait
    now[0] += 100
    r = post(ann, bid, names[30])
    assert r.headers["retry-after"] == "500" and r.json()["error"] == words_routes.too_many(500)
    assert words_routes.too_many(500).endswith("in 9 minutes.") and words_routes.too_many(40).endswith("in a minute.")
    again = post(ann, bid, names[0])  # a clip already made costs nothing and is not counted
    assert again.status_code == 200 and again.json()["cached"] is True
    now[0] += 501
    assert post(ann, bid, names[30]).status_code == 200
    owner_bid = clips.book(clips.owner, OWNER)
    for w in ("Own" + n for n in letters(33)):
        assert post(clips.owner, owner_bid, w, headers=OWNER).status_code == 200


def test_paid_clips_count_towards_the_thirty_too(clips):
    ann, _ = paid_guest(clips)
    bid = clips.book(ann)
    names = letters(31)
    for n in names[:30]:
        assert post(ann, bid, n, engine="openai", voice="alloy").status_code == 200
    r = post(ann, bid, names[30], engine="openai", voice="alloy")
    assert r.status_code == 429 and r.json() == {"error": words_routes.too_many(int(r.headers["retry-after"]))}
    assert clips.ui.ledger.open_reservations() == []  # nothing was held for the refused clip
    assert post(ann, bid, names[0], engine="openai", voice="alloy").json()["cached"] is True


def test_a_cached_clip_settles_nothing_and_counts_for_nothing(clips):
    ann, ann_p = paid_guest(clips)
    bid = clips.book(ann)
    r = post(ann, bid, engine="openai", voice="alloy")
    assert r.status_code == 200, r.text
    assert r.json()["cached"] is False
    spent = clips.ui.ledger.spent(ann_p)
    assert spent == pytest.approx(0.002)
    for _ in range(35):
        assert post(ann, bid, engine="openai", voice="alloy").json()["cached"] is True
    assert clips.ui.ledger.open_reservations() == [] and clips.ui.ledger.spent(ann_p) == pytest.approx(spent)
    assert post(ann, bid).json()["cached"] is False
    for _ in range(35):
        assert post(ann, bid).json()["cached"] is True
    for w in letters(28):
        assert post(ann, bid, w).status_code == 200  # 30 made in all, paid ones too; cached repeats are not counted
    assert post(ann, bid, "Zedzzz").status_code == 429


def test_quick_taps_keep_only_the_latest_clip(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    bid = clips.book(ann)
    synth.hold()
    a = post(ann, bid, "Alpha").json()
    until(synth.started.is_set)
    b = post(ann, bid, "Bravo").json()
    c = post(ann, bid, "Charlie").json()
    assert ann.get(f"/api/v2/clips/{b['clip_id']}").json()["state"] == "cancelled"
    assert ann.get(f"/api/v2/clips/{c['clip_id']}").json()["state"] == "waiting"
    synth.gate.set()
    for x in (a, c):
        until(lambda x=x: ann.get(f"/api/v2/clips/{x['clip_id']}").json()["state"] == "done")
    assert [s[0] for s in synth.seen] == ["Alpha", "Charlie"]
    for w in letters(28):  # 2 clips were made, so 28 more fit in the 30
        assert post(ann, bid, w).status_code == 200
    assert post(ann, bid, "Zedzzz").status_code == 429


def test_a_superseded_paid_clip_gives_its_money_back(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, ann_p = paid_guest(clips)
    bid = clips.book(ann)
    synth.hold()
    post(ann, bid, "Alpha", engine="openai", voice="alloy")
    until(synth.started.is_set)
    post(ann, bid, "Bravo", engine="openai", voice="alloy")
    assert len(clips.ui.ledger.open_reservations()) == 2
    c = post(ann, bid, "Charlie", engine="openai", voice="alloy").json()
    assert sorted(r["what"] for r in clips.ui.ledger.open_reservations()) == ["Clip: Alpha", "Clip: Charlie"]
    synth.gate.set()
    until(lambda: ann.get(f"/api/v2/clips/{c['clip_id']}").json()["state"] == "done")
    until(lambda: clips.ui.ledger.open_reservations() == [])
    assert clips.ui.ledger.spent(ann_p) == pytest.approx(0.004)


def test_paid_clips_spend_from_the_allowance_up_to_the_month_cap(clips):
    ann, ann_p = paid_guest(clips)
    bid = clips.book(ann)
    assert post(ann, bid, engine="openai", voice="alloy").status_code == 200
    assert clips.ui.ledger.open_reservations() == []
    assert clips.ui.ledger.month_spend(ann_p, "Clip: ") == pytest.approx(0.002)
    assert post(ann, bid, engine="openai", voice="alloy").json()["cached"] is True
    assert clips.ui.ledger.month_spend(ann_p, "Clip: ") == pytest.approx(0.002)
    clips.ui.ledger.settle(clips.ui.ledger.reserve(ann_p, 0.0, "Clip: Seeded"), 0.248)
    r = post(ann, bid, "Brand", engine="openai", voice="alloy")
    assert r.status_code == 422
    assert r.json() == {"problems": [{"code": "clip_cap", "message": words_routes.CLIP_CAP_REACHED, "blocking": True,
                                      "fix": None, "lang": None, "speaker": None}]}
    assert words_routes.CLIP_CAP_REACHED == "You've used this month's $0.25 for hearing words with paid readers."
    assert post(ann, bid, "Brand").status_code == 200  # a local reader is not capped
    owner = clips.ui.people.owner()
    clips.ui.ledger.settle(clips.ui.ledger.reserve(owner, 0.0, "Clip: Seeded"), 0.5)
    obook = clips.book(clips.owner, OWNER)
    assert post(clips.owner, obook, engine="openai", voice="alloy", headers=OWNER).status_code == 200
    assert clips.ui.ledger.open_reservations() == []


def test_a_paid_clip_that_reports_no_cost_still_counts_for_the_cap(clips, synth):
    ann, ann_p = paid_guest(clips)
    synth.cost = 0.0
    assert post(ann, clips.book(ann), engine="openai", voice="alloy").status_code == 200
    assert clips.ui.ledger.month_spend(ann_p, "Clip: ") == pytest.approx(words_routes.MIN_CLIP_USD)


def test_a_clip_never_spends_past_the_allowance(clips):
    ann, ann_p = paid_guest(clips, usd=0.00001)
    r = post(ann, clips.book(ann), engine="openai", voice="alloy")
    assert r.status_code == 422
    (problem,) = r.json()["problems"]
    assert problem["code"] == "over_allowance" and problem["blocking"] is True
    assert problem["message"].startswith("This would cost about")
    assert clips.ui.ledger.open_reservations() == [] and clips.ui.ledger.spent(ann_p) == 0


def test_what_a_clip_can_ask_for(clips, monkeypatch):
    ann, _ = clips.guest(engines=["cosyvoice3", "fish-s2"])
    bob, _ = clips.guest("Bob")
    bid, bobs = clips.book(ann), clips.book(bob)
    bad = [(post(ann, bid, ""), words.WORD_EMPTY), (post(ann, bid, "a" * 61), words.WORD_TOO_LONG),
           (post(ann, bid, say="x" * 61), words.SAY_TOO_LONG)]
    for r, message in bad:
        assert r.status_code == 400 and r.json() == {"error": message}
    assert post(ann, bobs).status_code == 404
    assert post(ann, bid, voice="nothing-like-this").status_code == 404
    r = post(ann, bid, engine="openai", voice="alloy")
    assert r.status_code == 403 and r.json() == {"error": preflight.ENGINE_NOT_ALLOWED}
    r = post(ann, bid, engine="fish-s2")
    assert r.status_code == 412 and r.json() == {"error": preflight.ENGINE_NOT_INSTALLED}
    monkeypatch.setattr(preflight, "readiness", lambda *a, **k: None)
    monkeypatch.setattr(capabilities, "terms_due", lambda *a: None)  # S2's terms accepted
    why = capabilities.voice_reason(catalog.find(EN_VOICE), "fish-s2", clips.ui.owners)
    assert why
    r = post(ann, bid, engine="fish-s2")
    assert r.status_code == 409 and r.json() == {"error": why}


def test_a_guest_reads_a_failure_plainly(clips, synth):
    ann, _ = clips.guest()
    bid = clips.book(ann)
    synth.fail = RuntimeError("CUDA error: out of memory")
    cid = post(ann, bid).json()["clip_id"]
    got = ann.get(f"/api/v2/clips/{cid}").json()
    assert got["state"] == "error" and got["error"] == "Couldn't say this word. Try again." and "url" not in got
    # the lane keeps only its own strings (the cause is in the log): the owner and the guest read the same one
    assert clips.owner.get(f"/api/v2/clips/{cid}", headers=OWNER).json()["error"] == cliplane.FAILED
    assert not hasattr(words_routes, "CLIP_FAILED")
    synth.fail = native.Refused(503, "busy")
    cid = post(ann, bid, "Another").json()["clip_id"]
    assert ann.get(f"/api/v2/clips/{cid}").json()["error"] == cliplane.BUSY
    assert clips.owner.get(f"/api/v2/clips/{cid}", headers=OWNER).json()["error"] == cliplane.BUSY


def test_a_render_starts_only_after_the_clip_in_flight(clips, synth, monkeypatch):
    monkeypatch.setattr(words_routes, "INLINE_WAIT", 0.2)
    ann, _ = clips.guest()
    synth.hold()
    post(ann, clips.book(ann))
    until(synth.started.is_set)
    e = clips.queued(ann)
    time.sleep(0.7)  # longer than the queue's re-check
    # the queue marks it running as it begins to start it; the job itself waits for the clip
    assert clips.entry(ann, e["id"])["job_id"] is None and clips.renders.seen == []
    synth.gate.set()
    clips.renders.go.set()
    until(lambda: clips.state_of(ann, e["id"]) == "done")
    assert len(clips.renders.seen) == 1


def test_a_reader_that_is_not_set_up_answers_why_not_500(clips, monkeypatch):
    def not_ready(opts):
        raise native.NativeError("The native runtime is not ready: /home/someone/secret is missing")
    monkeypatch.setattr(cliplane.ClipLane, "_spec", staticmethod(not_ready))
    ann, _ = clips.guest()
    r = post(ann, clips.book(ann))
    assert r.status_code == 412 and r.json() == {"error": "This reader isn't ready yet. Ask the studio's owner."}
    r = post(clips.owner, clips.book(clips.owner, OWNER), headers=OWNER)
    assert r.status_code == 412 and r.json() == {"error": preflight.ENGINE_NOT_INSTALLED_OWNER}


def test_a_local_clip_with_no_voice_chosen_says_so(clips):
    ann, _ = clips.guest()
    r = post(ann, clips.book(ann), voice="")
    assert r.status_code == 400 and r.json() == {"error": "Choose a voice for the reader first."}


def test_a_paid_clip_that_fails_after_the_provider_spoke_is_charged_what_it_cost(clips, synth, monkeypatch):
    ann, ann_p = paid_guest(clips)
    bid = clips.book(ann)
    real = cliplane.ClipCache.put

    def full_disk(self, key, audio, sr):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(cliplane.ClipCache, "put", full_disk)
    r = post(ann, bid, engine="openai", voice="alloy")
    assert r.status_code == 200 and r.json()["state"] == "error"
    until(lambda: clips.ui.ledger.open_reservations() == [])
    assert clips.ui.ledger.month_spend(ann_p, "Clip: ") == pytest.approx(0.002)  # the provider was paid
    monkeypatch.setattr(cliplane.ClipCache, "put", real)
    synth.fail = RuntimeError("the provider refused")  # it failed before any audio: nothing is charged
    r = post(ann, bid, "Another", engine="openai", voice="alloy")
    assert r.status_code == 200 and r.json()["state"] == "error"
    until(lambda: clips.ui.ledger.open_reservations() == [])
    assert clips.ui.ledger.month_spend(ann_p, "Clip: ") == pytest.approx(0.002)


def _own_voice(clips, monkeypatch, tmp_path):
    import json

    import soundfile as sf

    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    wav = tmp_path / "v.wav"
    sf.write(str(wav), (0.3 * np.sin(np.arange(24000 * 7) / 9)).astype("float32"), 24000)
    v = catalog.add("narrator", wav, "Once there was a fox.", name="Narrator", gender="f", lang="en")
    clips.ui.owners.set("voice", v.id, "owner", origin="recorded")

    def retype(text):  # the transcript alone changes (a transcript fix accepted); the recording is untouched
        meta = v.path.parent / "meta.json"
        d = json.loads(meta.read_text(encoding="utf-8"))
        meta.write_text(json.dumps({**d, "transcript": text}), encoding="utf-8")
        (v.path.parent / "voice.txt").write_text(text, encoding="utf-8")
    return v, retype


def test_a_new_transcript_for_the_same_recording_is_a_new_clip(clips, synth, monkeypatch, tmp_path):
    v, retype = _own_voice(clips, monkeypatch, tmp_path)
    bid = clips.book(clips.owner, OWNER, text=lecture(MYSTERY))
    assert post(clips.owner, bid, voice=v.id, headers=OWNER).json()["cached"] is False
    retype("Once there was a red fox.")
    again = post(clips.owner, bid, voice=v.id, headers=OWNER).json()
    assert again["state"] == "done" and again["cached"] is False
    assert len(synth.seen) == 2


def test_a_recording_replaced_in_place_is_a_new_clip(clips, synth, monkeypatch, tmp_path):
    import os

    v, _ = _own_voice(clips, monkeypatch, tmp_path)
    bid = clips.book(clips.owner, OWNER, text=lecture(MYSTERY))
    assert post(clips.owner, bid, voice=v.id, headers=OWNER).json()["cached"] is False
    st = v.path.stat()
    data = v.path.read_bytes()
    v.path.write_bytes(data[:-64] + bytes(255 - b for b in data[-64:]))  # other bytes: same size, same time stamp
    os.utime(v.path, ns=(st.st_atime_ns, st.st_mtime_ns))
    again = post(clips.owner, bid, voice=v.id, headers=OWNER).json()
    assert again["cached"] is False and len(synth.seen) == 2


def test_a_plain_clip_is_said_as_written_and_not_marked_heard(clips, synth):
    bid = clips.book(clips.owner, OWNER, text=lecture(MYSTERY))
    lane = clips.ui.lane
    opts = jobs_opts(clips, bid)
    sentence = "It is a truth universally acknowledged, that Zarathustra reads."
    req = cliplane.ClipRequest("check:owner", "", sentence, None, opts, "check:v", "stamp", "en", plain=True)
    clip = lane.submit(req, lane.prepare(req))
    assert clip.done.wait(5) and clip.state == "done" and not clip.as_written
    assert synth.seen[-1] == (sentence, None, sentence)  # no lexicon, no full stop added


def jobs_opts(clips, bid):
    from folivox.pipeline import RenderOptions

    v = catalog.find(EN_VOICE)
    return RenderOptions(output=clips.tmp_path / "x.m4b", voice_wav=v.path, voice_text=v.transcript, lang="en",
                         tts="cosyvoice3", qa=False, max_takes=1)


# ---- a reader's sample of the book's line, for Try another reader (reader choice, 2026-12-03)
def sample(c, bid, engine="cosyvoice3", voice=EN_VOICE, headers=None, **extra):
    return c.post("/api/v2/clips", json={"book_id": bid, "sample": True, "engine": engine, "voice": voice, **extra},
                  headers=headers or {})


def test_a_sample_clip_reads_the_books_line_with_the_books_words(clips, synth):
    from test_ui_words import put

    ann, _ = clips.guest()
    bid = clips.book(ann)
    assert put(ann, bid, "quiet", "kwy-et", "book").status_code == 200
    r = sample(ann, bid)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "done"
    word, say, text = synth.seen[-1]
    assert (word, say) == ("", None)
    assert text.startswith("Once there was a fox in a") and "kwy" in text and "quiet" not in text


def test_a_sample_clip_is_cached_per_reader_and_voice(clips, synth):
    ann, _ = paid_guest(clips)
    bid = clips.book(ann)
    assert sample(ann, bid).json()["cached"] is False
    assert sample(ann, bid).json()["cached"] is True
    assert len(synth.seen) == 1
    other_voice = next(v.id for v in catalog.bundled() if v.lang == "en" and v.id != EN_VOICE)
    assert sample(ann, bid, voice=other_voice).json()["cached"] is False
    online = sample(ann, bid, engine="openai", voice="alloy")
    assert online.status_code == 200, online.text
    assert online.json()["cached"] is False and synth.engines == ["cosyvoice3", "cosyvoice3", "openai"]


def test_a_sample_clip_passes_the_licence_gate(clips, synth, monkeypatch):
    real = preflight.studio_env
    monkeypatch.setattr(preflight, "studio_env", lambda state: replace(
        real(state), installed=lambda e: True, weights_ready=lambda e: True, licence_accepted=lambda e: True))
    ann, _ = clips.guest(engines=["cosyvoice3", "fish-drama3"])
    r = sample(ann, clips.book(ann), engine="fish-drama3")
    assert r.status_code == 412 and r.json()["error"] == preflight.TERMS_NEEDED
    assert synth.seen == []


def test_a_sample_clip_names_no_sentence_or_tag(clips):
    ann, _ = clips.guest()
    bid = clips.book(ann)
    assert sample(ann, bid, use="c0.b0.0").status_code == 400
    assert sample(ann, bid, tone={"chapter": 0, "b": 0, "at": 0, "tag": "whisper", "with": True}).status_code == 400


# ---- a character's own line, for the cast's ▶ (Characters phase 2, Task 9)
def line(c, bid, speaker, engine="cosyvoice3", voice=EN_VOICE, headers=None, **extra):
    return c.post("/api/v2/clips", json={"book_id": bid, "line": {"speaker": speaker}, "engine": engine,
                                         "voice": voice, **extra}, headers=headers or {})


def test_a_line_clip_reads_the_characters_own_line(clips, synth):
    from test_ui_v2_cast import cast_tale

    ann, _ = clips.guest()
    bid = cast_tale(clips, ann)
    r = line(ann, bid, 2)
    assert r.status_code == 200, r.text
    word, say, text = synth.seen[-1]
    assert (word, say) == ("", None) and "Fine, but the lantern has no oil" in text
    assert line(ann, bid, 1).status_code == 200
    assert "Come here at once" in synth.seen[-1][2]


def test_a_line_clip_names_a_character_of_the_book(clips, synth):
    from test_ui_v2_cast import cast_tale

    ann, _ = clips.guest()
    bob, _ = clips.guest("Bob")
    bid = cast_tale(clips, ann)
    r = line(bob, bid, 1)
    assert r.status_code == 404 and r.json() == {"error": "Not found"}
    for bad in (9, 0, "1", True, None):
        r = ann.post("/api/v2/clips", json={"book_id": bid, "line": {"speaker": bad}, "engine": "cosyvoice3",
                                            "voice": EN_VOICE})
        assert r.status_code == 400, (bad, r.text)
    assert line(ann, bid, 1, sample=True).status_code == 400
    assert line(ann, bid, 1, use="c0.b0.0").status_code == 400
    assert synth.seen == []


def test_a_line_clip_on_a_paid_reader_is_charged_as_any_clip(clips, synth):
    from test_ui_v2_cast import cast_tale

    ann, p = paid_guest(clips)
    bid = cast_tale(clips, ann)
    r = line(ann, bid, 1, engine="openai", voice="alloy")
    assert r.status_code == 200, r.text
    until(lambda: clips.ui.ledger.open_reservations() == [])
    assert clips.ui.ledger.month_spend(p, words_routes.CLIP_PREFIX) > 0
