"""The automatic re-make (Wave 2, owner decision Q3): which parts a respelling touches, then the settle, supersede,
undo, cancel and a paid reader's ask. Text: The Odyssey, after Butler's translation (public domain)."""
from __future__ import annotations

import json

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")

from test_ui_v2_jobs import OWNER, PAID_USD, paid, studio, until  # noqa: E402, F401

from folivox.journal import Journal, Take  # noqa: E402
from folivox.text.chunk import Chunk  # noqa: E402
from folivox.tts import builds  # noqa: E402
from folivox.ui import preflight, remake  # noqa: E402

ODYSSEY = [  # three chapters, "Telemachus" in two parts
    ["Tell me, O Muse, of that ingenious hero who travelled far and wide.",
     "Telemachus sat among the suitors, heavy at heart."],
    ["When the child of morning, rosy-fingered Dawn, appeared, the son of Ulysses rose and dressed himself."],
    ["Then Telemachus answered him and said, Mentor, I will go to the ships.",
     "The goddess went down to the ships and spoke to the swineherd."],
]
TALE = "\n\n".join(f"Chapter {i + 1}\n\n" + "\n\n".join(parts) for i, parts in enumerate(ODYSSEY)) + "\n"
OTHER = [["The hound Argos lay on the dung heap before the gate."]]


def journaled(work, chapters=ODYSSEY):
    """A finished render's journal: every part made and kept."""
    j = Journal(work)
    j.set_plan([(f"Chapter {i + 1}", [Chunk(k, t, t, 0.5) for k, t in enumerate(parts)])
                for i, parts in enumerate(chapters)], "voice", "settings")
    j.set_meta(lang="en")
    for c in j.chunks():
        j.record(Take(c.key, 5.0, 0.0, c.source, 1, 1.0))
        j.audio_path(c.key).write_bytes(b"fLaC take")
    keys = {c.source: c.key for c in j.chunks()}
    j.close()
    return keys


def made(studio, c, text=TALE, chapters=ODYSSEY, headers=None, name="Tale.txt", **over):  # noqa: F811
    """A finished render of a book, with its journal; (entry id, {part text: key})."""
    studio.renders.go.set()
    r = c.post("/api/v2/books", files={"file": (name, text.encode())}, headers=headers or {})
    assert r.status_code == 200, r.text
    e = studio.queued(c, headers, book=r.json()["book_id"], **over)
    until(lambda: studio.entry(c, e["id"], headers)["state"] == "done")
    return e["id"], journaled(studio.ui.queue.get(e["id"]).payload["work_dir"], chapters)


def test_touched_lists_only_parts_with_the_word(studio):  # noqa: F811
    ann, ann_p = studio.guest()
    eid, keys = made(studio, ann)
    [t] = remake.touched(studio.ui, ann_p.id, "telemachus")
    assert t["entry_id"] == eid and t["title"] == "Tale"
    assert sorted(t["keys"]) == sorted(keys[s] for s in (ODYSSEY[0][1], ODYSSEY[2][0]))


def test_two_books_both_touched(studio):  # noqa: F811
    ann, ann_p = studio.guest()
    first, _ = made(studio, ann)
    second, _ = made(studio, ann, text=TALE.replace("Tell me", "Sing to me"), name="Book II.txt")
    assert {t["entry_id"] for t in remake.touched(studio.ui, ann_p.id, "Telemachus")} == {first, second}


def test_a_book_without_the_word_is_left_out(studio):  # noqa: F811
    ann, ann_p = studio.guest()
    made(studio, ann, text="Chapter 1\n\n" + OTHER[0][0] + "\n", chapters=OTHER, name="Argos.txt")
    assert remake.touched(studio.ui, ann_p.id, "Telemachus") == []
    bob, bob_p = studio.guest("Bob")
    made(studio, bob)
    assert remake.touched(studio.ui, ann_p.id, "Telemachus") == []  # another person's books are theirs


def test_only_the_latest_render_of_a_book_and_voice(studio):  # noqa: F811
    ann, ann_p = studio.guest()
    eid, _ = made(studio, ann)
    book = studio.ui.queue.get(eid).book_id
    studio.renders.go.set()
    again = studio.queued(ann, book=book)
    until(lambda: studio.entry(ann, again["id"])["state"] == "done")
    journaled(studio.ui.queue.get(again["id"]).payload["work_dir"])
    assert [t["entry_id"] for t in remake.touched(studio.ui, ann_p.id, "Telemachus")] == [again["id"]]


def test_a_missing_output_is_left_out(studio):  # noqa: F811
    ann, ann_p = studio.guest()
    eid, _ = made(studio, ann)
    from pathlib import Path

    Path(studio.ui.queue.get(eid).payload["output"]["path"]).unlink()
    assert remake.touched(studio.ui, ann_p.id, "Telemachus") == []


def test_paid_estimate_counts_only_touched_characters(studio):  # noqa: F811
    ann, ann_p = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    eid, keys = made(studio, ann, **paid())
    [t] = remake.touched(studio.ui, ann_p.id, "Telemachus")
    touched = len(ODYSSEY[0][1]) + len(ODYSSEY[2][0])
    every = sum(len(p) for ch in ODYSSEY for p in ch)
    assert remake.paid(studio.ui, eid, t["keys"]) == pytest.approx(PAID_USD * touched / every)
    free, _ = made(studio, ann, text=TALE.replace("Tell me", "Sing"), name="Book II.txt")
    assert remake.paid(studio.ui, free, [keys[ODYSSEY[0][1]]]) is None


# ---- B3: the settle, supersede, undo, cancel, a paid reader's ask -------------------------------------------------

class Clock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(studio):  # noqa: F811
    c = Clock()
    studio.ui.remakes.clock = c
    return c


def respell(c, bid, say, word="Telemachus", headers=None):
    r = c.put(f"/api/v2/books/{bid}/words/{word}", json={"say": say, "scope": "yours"}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()["remake"]


def remakes_of(studio, eid):  # noqa: F811
    return [e for e in studio.ui.queue.entries(None) if e.payload.get("remake_of") == eid]


def strip(c, rid):
    return next(r for r in c.get("/api/v2/remakes").json()["remakes"] if r["id"] == rid)


def test_a_save_queues_after_ten_quiet_seconds(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    pending = respell(ann, bid, "tel-em-uh-kus")
    assert pending["state"] == "soon" and pending["due"] == clock.now + remake.SETTLE_SECONDS
    assert pending["books"] == [{"title": "Tale", "parts": 2, "entry_id": eid, "book_id": bid}]
    clock.now += 9
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    clock.now += 1
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    assert new.payload["remake"] == {"word": "Telemachus", "say": "tel-em-uh-kus", "parts": 2}
    assert new.payload["chapters"] == studio.ui.queue.get(eid).payload["chapters"]
    until(lambda: strip(ann, pending["id"])["state"] == "done")
    assert remakes_of(studio, eid) == []  # done: the book keeps one row


def test_three_saves_within_the_settle_make_one_remake(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    for say in ("tel-em-ah-kus", "tel-em-uh-kus", "tel-uh-mah-kus"):
        last = respell(ann, bid, say)
        clock.now += 3
    assert [r["id"] for r in ann.get("/api/v2/remakes").json()["remakes"]] == [last["id"]]
    assert last["before"] == ""  # Undo puts back the way before the first of them
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    assert new.payload["remake"]["say"] == "tel-uh-mah-kus"
    studio.renders.go.set()


def test_a_second_edit_supersedes_the_running_remake(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    first = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [running] = remakes_of(studio, eid)
    until(lambda: strip(ann, first["id"])["state"] == "running")
    second = respell(ann, bid, "tel-uh-mah-kus")
    assert second["again"] is True and second["state"] == "soon"
    until(lambda: studio.ui.queue.get(running.id) is None)  # stopped at the next part, and gone from the list
    assert [r["id"] for r in ann.get("/api/v2/remakes").json()["remakes"]] == [second["id"]]
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    assert new.payload["remake"]["say"] == "tel-uh-mah-kus"
    j = Journal(studio.ui.queue.get(eid).payload["work_dir"])
    try:
        assert all(j.is_done(k) for k in keys.values())  # the earlier takes are set aside, not lost
    finally:
        j.close()
    studio.renders.go.set()
    until(lambda: strip(ann, second["id"])["state"] == "done")


def test_undo_puts_the_old_respelling_back_and_queues_nothing(studio, clock):  # noqa: F811
    ann, ann_p = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    respell(ann, bid, "tel-em-ah-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: remakes_of(studio, eid) == [])
    pending = respell(ann, bid, "tel-uh-mah-kus")
    assert pending["before"] == "tel-em-ah-kus"
    assert ann.post(f"/api/v2/remakes/{pending['id']}/undo").status_code == 200
    clock.now += 2 * remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    words = ann.get(f"/api/v2/books/{bid}/words?engine=cosyvoice3").json()["words"]
    assert next(w for w in words if w["word"] == "Telemachus")["say"] == "tel-em-ah-kus"


def test_cancel_leaves_the_book_as_it_was(studio, clock):  # noqa: F811
    from pathlib import Path

    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    out = dict(studio.ui.queue.get(eid).payload["output"])
    before = Path(out["path"]).read_bytes()
    studio.renders.go.clear()
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] == "running")
    assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200
    until(lambda: strip(ann, pending["id"])["state"] == "cancelled")
    assert remakes_of(studio, eid) == []
    assert studio.ui.queue.get(eid).payload["output"] == out and Path(out["path"]).read_bytes() == before
    words = ann.get(f"/api/v2/books/{bid}/words?engine=cosyvoice3").json()["words"]
    assert next(w for w in words if w["word"] == "Telemachus")["say"] == "tel-em-uh-kus"
    studio.renders.go.set()
    assert ann.post(f"/api/v2/remakes/{pending['id']}/confirm").status_code == 200  # Try again
    until(lambda: strip(ann, pending["id"])["state"] == "done")


def test_a_respelling_re_makes_an_s2_book_only_after_the_licence_is_accepted(studio, clock):  # noqa: F811
    """Review finding 2: the re-make of a book made with Fish S2 before its licence was accepted queues nothing and
    says why; Try again asks the licence first, then makes it."""
    ann, p = studio.guest(engines=["cosyvoice3", "fish-s2"])
    eid, _ = made(studio, ann)
    studio.ui.queue.get(eid).payload["engine"] = "fish-s2"  # made with Fish S2 before the terms existed
    bid = studio.ui.queue.get(eid).book_id
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    got = strip(ann, pending["id"])
    assert (got["state"], got["why"]) == ("error", preflight.TERMS_NEEDED)
    r = ann.post(f"/api/v2/remakes/{pending['id']}/confirm")
    assert r.status_code == 422 and r.json()["problems"][0]["code"] == "terms_needed"
    assert remakes_of(studio, eid) == []
    studio.ui.people.accept_terms(p.id, builds.load().licences["fish-research"])
    studio.renders.go.clear()
    assert ann.post(f"/api/v2/remakes/{pending['id']}/confirm").status_code == 200
    assert len(remakes_of(studio, eid)) == 1
    studio.renders.go.set()


def test_a_respelling_re_makes_a_cast_book_only_with_a_cast_that_can_read_it(studio, clock):  # noqa: F811
    """Review m3: the automatic re-make of a book made by its cast checks the cast first; refused, it queues nothing
    and says why."""
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    entry = studio.ui.queue.get(eid)
    entry.payload["options"]["use_markup"] = True  # made by its cast, whose markup is gone since
    pending = respell(ann, entry.book_id, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    got = strip(ann, pending["id"])
    assert (got["state"], got["why"]) == ("error", preflight.NO_CAST)


def test_done_replaces_the_download(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    until(lambda: strip(ann, pending["id"])["state"] == "done")
    original = studio.ui.queue.get(eid)
    assert original.payload["output"]["at"] >= new.payload["output"]["at"]  # the re-make's file is the download
    assert original.job_id == new.job_id
    assert [j["id"] for j in ann.get("/api/v2/jobs").json()["jobs"]] == [eid]
    assert strip(ann, pending["id"])["done"] == 2


def test_a_paid_reader_asks_first(studio, clock):  # noqa: F811
    ann, ann_p = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    eid, _ = made(studio, ann, **paid())
    bid = studio.ui.queue.get(eid).book_id
    pending = respell(ann, bid, "tel-em-uh-kus")
    assert pending["state"] == "ask" and pending["usd"] > 0 and pending["engine"] == "openai"
    assert "OpenAI" not in json.dumps(pending)  # the page names the reader, by a trait for a guest (review I1)
    clock.now += 2 * remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    left = studio.ui.ledger.left(ann_p)
    studio.renders.go.clear()  # the re-make waits, so it is still listed when it is read (T2)
    assert ann.post(f"/api/v2/remakes/{pending['id']}/confirm").status_code == 200
    [new] = remakes_of(studio, eid)
    assert new.payload["confirm_cost"] is True and new.payload["usd"] == pytest.approx(pending["usd"])
    assert studio.ui.ledger.left(ann_p) < left
    studio.renders.go.set()


REMAKE_ROUTES = [("POST", "/undo"), ("POST", "/cancel"), ("POST", "/confirm")]


@pytest.mark.parametrize("method,suffix", REMAKE_ROUTES)
def test_route_matrix_remakes(studio, clock, method, suffix):  # noqa: F811
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    eid, _ = made(studio, ann)
    pending = respell(ann, studio.ui.queue.get(eid).book_id, "tel-em-uh-kus")
    assert bob.request(method, f"/api/v2/remakes/{pending['id']}{suffix}").status_code == 404
    assert bob.get("/api/v2/remakes").json() == {"remakes": []}
    assert ann.request(method, f"/api/v2/remakes/nope{suffix}").status_code == 404


def test_a_word_no_book_reads_queues_nothing(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    assert respell(ann, studio.ui.queue.get(eid).book_id, "ar-gos", word="Argos") is None


# ---- the 2026-12-02 review ----------------------------------------------------------------------------------------

def work_of(studio, eid):  # noqa: F811
    return studio.ui.queue.get(eid).payload["work_dir"]


def test_a_retake_during_a_remake_waits_for_it(studio, clock):  # noqa: F811
    """C1: a part made again while a re-make of the same book runs would lose its take under the re-make, which
    already chose its parts: it waits until the re-make ends, and only then is its take forgotten."""
    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [running] = remakes_of(studio, eid)
    until(lambda: strip(ann, pending["id"])["state"] == "running")
    other = keys[ODYSSEY[1][0]]  # a part in another chapter
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [other]})
    assert r.status_code == 202, r.text
    assert r.json()["after_remake"] is True
    j = Journal(work_of(studio, eid))
    try:
        assert j.take(other) is not None  # nothing is forgotten while the re-make runs
    finally:
        j.close()
    assert [e.id for e in remakes_of(studio, eid)] == [running.id]
    studio.renders.go.set()
    until(lambda: strip(ann, pending["id"])["state"] == "done")

    def retaken():
        j = Journal(work_of(studio, eid))
        try:
            return j.meta(f"retake_{other}") == 1 and j.take(other) is not None
        finally:
            j.close()
    until(retaken)
    until(lambda: remakes_of(studio, eid) == [])


def test_a_remake_missing_a_part_never_becomes_the_download(studio, clock):  # noqa: F811
    """C1's backstop: a re-make writes beside the book, and its file becomes the download only when every part of the
    book is there; otherwise the old download stays and the book says the re-make failed."""
    from pathlib import Path

    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    out = dict(studio.ui.queue.get(eid).payload["output"])
    Path(out["path"]).write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output={**out, **_rec(out["path"])})
    out = dict(studio.ui.queue.get(eid).payload["output"])
    studio.renders.go.clear()
    studio.renders.parts = False  # this render makes nothing: the part below stays missing
    pending = respell(ann, bid, "tel-em-uh-kus")
    seen = len(studio.renders.seen)
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    until(lambda: len(studio.renders.seen) > seen)  # the render has its options (N4: "running" comes first)
    assert Path(studio.renders.seen[-1].output) != Path(out["path"])  # it writes beside the book
    assert studio.renders.seen[-1].whole is True
    j = Journal(work_of(studio, eid))
    j.db.execute("DELETE FROM takes WHERE key = ?", (keys[ODYSSEY[1][0]],))
    j.db.commit()
    j.close()
    studio.renders.go.set()
    until(lambda: strip(ann, pending["id"])["state"] == "error")
    assert studio.ui.queue.get(eid).payload["output"] == out
    assert Path(out["path"]).read_bytes() == b"old book"
    got = studio.entry(ann, eid)
    assert got["missing"] is False and got["last_remake"]["state"] == "error"


def _rec(path):
    from folivox.ui import outputs

    return outputs.record(__import__("pathlib").Path(path), seconds=None, chapters=None, now=0.0)


def test_a_finished_remake_replaces_the_file_where_the_book_was(studio, clock):  # noqa: F811
    from pathlib import Path

    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    where = studio.ui.queue.get(eid).payload["output"]["path"]
    Path(where).write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output=_rec(where))
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] == "done")
    rec = studio.ui.queue.get(eid).payload["output"]
    assert rec["path"] == where and Path(where).read_bytes() == b"m4b"
    assert studio.entry(ann, eid)["missing"] is False and studio.entry(ann, eid)["last_remake"] is None


def test_a_cancelled_remake_puts_the_plan_back(studio, clock):  # noqa: F811
    """I6: the re-make plans the book again in its journal; stopped, the journal is the finished book's again, so
    its places to listen to and its flags stay."""
    from folivox.text.chunk import Chunk as C

    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    work = work_of(studio, eid)
    studio.renders.go.clear()
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] == "running")
    j = Journal(work)  # what the re-make's plan does to the journal
    said, source = "Tel-em-uh-kus sat among the suitors.", "Telemachus sat among the suitors."
    j.set_plan([("Chapter 1", [C(0, said, source, 0.5)])], "voice", "settings")
    j.close()
    assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200
    until(lambda: strip(ann, pending["id"])["state"] == "cancelled")
    j = Journal(work)
    try:
        assert sorted(c.key for c in j.chunks()) == sorted(keys.values())
        assert [t for _, t in j.chapters()] == ["Chapter 1", "Chapter 2", "Chapter 3"]
    finally:
        j.close()
    studio.renders.go.set()


def test_a_paid_retake_shows_its_price_and_asks_first(studio):  # noqa: F811
    """I1: Make this part again on a paid reader says what it costs and waits for a yes."""
    ann, ann_p = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    eid, keys = made(studio, ann, **paid())
    studio.renders.go.clear()
    key = keys[ODYSSEY[1][0]]
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [key]})
    assert r.status_code == 422, r.text
    got = r.json()
    assert got["problems"][0]["code"] == "confirm_cost" and got["usd"] > 0 and got["engine"] == "openai"
    # no model's name and no price in the words: the page says both, as the reader shows them (review I1, I7)
    assert "OpenAI" not in r.text and "$" not in got["problems"][0]["message"]
    assert remakes_of(studio, eid) == []
    left = studio.ui.ledger.left(ann_p)
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [key], "confirm_cost": True})
    assert r.status_code == 202, r.text
    [new] = remakes_of(studio, eid)
    assert new.payload["confirm_cost"] is True and new.payload["usd"] == pytest.approx(got["usd"])
    assert studio.ui.ledger.left(ann_p) < left
    studio.renders.go.set()


def test_a_paid_reader_with_no_known_price_asks_too(studio, clock, monkeypatch):  # noqa: F811
    """I1: an unknown price on a paid reader is never free: the strip asks, saying the price can't be known."""
    ann, _ = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    eid, keys = made(studio, ann, **paid())
    bid = studio.ui.queue.get(eid).book_id
    monkeypatch.setattr(remake, "paid", lambda state, entry_id, keys: None)
    pending = respell(ann, bid, "tel-em-uh-kus")
    assert pending["state"] == "ask" and pending["usd"] is None and pending["paid"] is True
    clock.now += 2 * remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    studio.renders.go.clear()
    assert ann.post(f"/api/v2/remakes/{pending['id']}/confirm").status_code == 200
    [new] = remakes_of(studio, eid)
    assert new.payload["confirm_cost"] is True
    studio.renders.go.set()


def test_the_owner_editing_a_guests_words_remakes_nothing(studio, clock):  # noqa: F811
    """I2: only a book's owner starts re-makes of their books."""
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    assert respell(studio.owner, bid, "tel-em-uh-kus", headers=OWNER) is None
    clock.now += 2 * remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    assert ann.get("/api/v2/remakes").json() == {"remakes": []}


def test_the_owner_cannot_confirm_or_retake_a_guests_book(studio, clock):  # noqa: F811
    """I2: the guest decides: the owner neither sees nor confirms their re-make, nor makes a part of their book again
    (the owner can still cancel any job in Queue)."""
    ann, _ = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    eid, keys = made(studio, ann, **paid())
    pending = respell(ann, studio.ui.queue.get(eid).book_id, "tel-em-uh-kus")
    assert studio.owner.get("/api/v2/remakes", headers=OWNER).json() == {"remakes": []}
    r = studio.owner.post(f"/api/v2/remakes/{pending['id']}/confirm", headers=OWNER)
    assert r.status_code == 404, r.text
    r = studio.owner.post(f"/api/v2/jobs/{eid}/retake", headers=OWNER,
                          json={"keys": [keys[ODYSSEY[1][0]]], "confirm_cost": True})
    assert r.status_code == 403, r.text
    assert remakes_of(studio, eid) == []


def test_the_owners_own_word_list_remakes_only_the_owners_books(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    guest_entry, _ = made(studio, ann)
    mine, _ = made(studio, studio.owner, headers=OWNER, name="Mine.txt")
    pending = respell(studio.owner, studio.ui.queue.get(mine).book_id, "tel-em-uh-kus", headers=OWNER)
    assert [b["entry_id"] for b in pending["books"]] == [mine]
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, guest_entry) == []


def test_a_confirm_that_cannot_pay_for_every_book_queues_nothing(studio, clock):  # noqa: F811
    """I5: the whole price is checked first, so a confirm never leaves one book queued and paid for."""
    ann, ann_p = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    first, _ = made(studio, ann, **paid())
    second, _ = made(studio, ann, text=TALE.replace("Tell me", "Sing"), name="Book II.txt", **paid())
    pending = respell(ann, studio.ui.queue.get(first).book_id, "tel-em-uh-kus")
    assert len(pending["books"]) == 2
    left = studio.ui.ledger.left(ann_p)
    studio.ui.people.update(ann_p.id, allowance_usd=(5.0 - left) + pending["usd"] * 0.75)  # enough for one book
    left = studio.ui.ledger.left(studio.ui.people.get(ann_p.id))
    r = ann.post(f"/api/v2/remakes/{pending['id']}/confirm")
    assert r.status_code == 422, r.text
    assert remakes_of(studio, first) == [] and remakes_of(studio, second) == []
    assert studio.ui.ledger.left(studio.ui.people.get(ann_p.id)) == pytest.approx(left)
    assert strip(ann, pending["id"])["state"] == "ask" and strip(ann, pending["id"])["entries"] == []


def test_a_failed_retake_is_kept_on_the_book(studio):  # noqa: F811
    """I7: a part made again that failed says so on the book's row, with what to try again."""
    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    key = keys[ODYSSEY[1][0]]
    studio.renders.fail = "the reader stopped"
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [key]})
    assert r.status_code == 202, r.text
    until(lambda: remakes_of(studio, eid) == [])
    last = studio.entry(ann, eid)["last_remake"]
    assert last["state"] == "error" and last["keys"] == [key] and last["word"] == ""
    studio.renders.fail = None
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [key]})
    assert r.status_code == 202, r.text
    until(lambda: remakes_of(studio, eid) == [])
    assert studio.entry(ann, eid)["last_remake"] is None


def test_a_remakes_books_name_their_book(studio, clock):  # noqa: F811
    """I9: Words to check shows a re-make only on a book it touches."""
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    pending = respell(ann, bid, "tel-em-uh-kus")
    assert pending["books"] == [{"title": "Tale", "parts": 2, "entry_id": eid, "book_id": bid}]


# ---- the 2026-12-02 re-review --------------------------------------------------------------------------------------

def cross_device(monkeypatch, *roots):
    """rename(2) across two mount points, as /work and /audiobooks are in the container: EXDEV between the roots."""
    import errno
    import os
    from pathlib import Path

    real_replace, real_rename = os.replace, os.rename

    def root(p):
        p = Path(p).resolve() if Path(p).exists() else Path(p).parent.resolve() / Path(p).name
        return next((r for r in roots if p.is_relative_to(r)), None)

    def check(src, dst):
        if root(src) != root(dst):
            raise OSError(errno.EXDEV, "Invalid cross-device link", str(src))

    monkeypatch.setattr(os, "replace", lambda s, d, **k: (check(s, d), real_replace(s, d, **k))[1])
    monkeypatch.setattr(os, "rename", lambda s, d, **k: (check(s, d), real_rename(s, d, **k))[1])
    monkeypatch.setattr(Path, "rename", lambda self, t: (check(self, t), real_rename(self, t), Path(t))[2])
    monkeypatch.setattr(Path, "replace", lambda self, t: (check(self, t), real_replace(self, t), Path(t))[2])


def test_a_remake_made_on_another_volume_becomes_the_download(studio, clock, tmp_path, monkeypatch):  # noqa: F811
    """N1: the image keeps the work dir and the audiobooks on two volumes; the re-make's file still lands where the
    book was, and the old one goes only as it lands."""
    from pathlib import Path

    monkeypatch.setenv("FOLIVOX_WORK_DIR", str(tmp_path / "work"))
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    where = studio.ui.queue.get(eid).payload["output"]["path"]
    assert Path(work_of(studio, eid)).is_relative_to(tmp_path / "work")
    Path(where).write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output=_rec(where))
    cross_device(monkeypatch, (tmp_path / "work").resolve(), (tmp_path / "audiobooks").resolve())
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] in ("done", "error"))
    assert strip(ann, pending["id"])["state"] == "done"
    assert Path(where).read_bytes() == b"m4b" and studio.entry(ann, eid)["last_remake"] is None
    assert sorted(p.name for p in Path(where).parent.iterdir() if p.name.startswith(".")) == []  # nothing left over


@pytest.mark.parametrize("folder", [False, True])
def test_replace_across_volumes_keeps_the_old_one_until_the_new_one_is_in(tmp_path, monkeypatch, folder):
    from folivox.ui import outputs

    work, books = tmp_path / "work", tmp_path / "audiobooks"
    work.mkdir()
    books.mkdir()
    new, dest = work / "Tale.m4b", books / "Tale.m4b"
    if folder:
        new.mkdir()
        (new / "01.mp3").write_bytes(b"new")
        dest.mkdir()
        (dest / "01.mp3").write_bytes(b"old")
    else:
        new.write_bytes(b"new")
        dest.write_bytes(b"old")
    cross_device(monkeypatch, work.resolve(), books.resolve())
    outputs.replace(new, dest)
    assert ((dest / "01.mp3") if folder else dest).read_bytes() == b"new"
    assert not new.exists() and sorted(p.name for p in books.iterdir()) == ["Tale.m4b"]


def test_a_remake_whose_file_cannot_be_moved_still_ends(studio, clock, monkeypatch):  # noqa: F811
    """N1: whatever the last step raises, the re-make ends as a failure: the book keeps its file and its plan and
    says so, the strip ends, the book keeps one row, and nothing stays held behind it."""
    import errno

    from folivox.ui import outputs

    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    out = dict(studio.ui.queue.get(eid).payload["output"])

    def exdev(new, dest):
        raise OSError(errno.EXDEV, "Invalid cross-device link", str(new))

    monkeypatch.setattr(outputs, "replace", exdev)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] in ("done", "error"))
    assert strip(ann, pending["id"])["state"] == "error"
    until(lambda: remakes_of(studio, eid) == [])
    assert [j["id"] for j in ann.get("/api/v2/jobs").json()["jobs"]] == [eid]
    got = studio.entry(ann, eid)
    assert got["last_remake"]["state"] == "error" and studio.ui.queue.get(eid).payload["output"] == out
    j = Journal(work_of(studio, eid))
    try:
        assert sorted(c.key for c in j.chunks()) == sorted(keys.values())
    finally:
        j.close()
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [keys[ODYSSEY[1][0]]]})
    assert r.status_code == 202 and r.json()["after_remake"] is False


def test_cancel_stops_a_remake_held_behind_a_retake(studio, clock):  # noqa: F811
    """N2: Cancel re-making also stops a book whose re-make waits behind a part made again."""
    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [keys[ODYSSEY[1][0]]]})
    assert r.status_code == 202 and r.json()["after_remake"] is False
    [retake] = remakes_of(studio, eid)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert [e.id for e in remakes_of(studio, eid)] == [retake.id]  # held behind the retake
    assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200
    assert strip(ann, pending["id"])["state"] == "cancelled"
    seen = len(studio.renders.seen)
    studio.renders.go.set()
    until(lambda: remakes_of(studio, eid) == [])
    assert len(studio.renders.seen) == seen and strip(ann, pending["id"])["state"] == "cancelled"


@pytest.mark.parametrize("fails", [True, False])
def test_a_start_that_queues_nothing_holds_nothing(studio, fails):  # noqa: F811
    """N3: work that arrives while a start is under way waits for it; a start that fails, or that queues nothing,
    lets it run at once, so no later retake of the book is held for good."""
    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    ran = []

    def first():
        assert studio.ui.when_free(eid, lambda: ran.append("second")) is False  # arrives while the first starts
        if fails:
            raise RuntimeError("e.g. OverAllowance in the first retake's requeue")

    if fails:
        with pytest.raises(RuntimeError):
            studio.ui.when_free(eid, first)
    else:
        assert studio.ui.when_free(eid, first) is True
    assert ran == ["second"]
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [keys[ODYSSEY[1][0]]]})
    assert r.status_code == 202 and r.json()["after_remake"] is False


def test_a_held_retake_is_dropped_at_a_restart_with_a_note(studio, clock):  # noqa: F811
    """N3: what waits for a book is in memory; a restart drops it, and the book says the part was not made again."""
    from starlette.testclient import TestClient
    from test_ui_v2_jobs import BASE

    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] == "running")
    other = keys[ODYSSEY[1][0]]
    assert ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [other]}).json()["after_remake"] is True
    studio.renders.go.set()
    until(lambda: remakes_of(studio, eid) == [])
    studio.renders.go.clear()
    pending = respell(ann, bid, "tel-uh-mah-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] == "running")
    assert ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [other]}).json()["after_remake"] is True
    saved = studio.ui.data_dir / "queue.json"
    crashed = saved.read_text(encoding="utf-8")  # as the disk had it when the power went
    studio.ui.queue.stop()
    saved.write_text(crashed, encoding="utf-8")
    studio.app, studio.owner = studio.make()
    (ann,) = [TestClient(studio.app, base_url=BASE, follow_redirects=False, cookies=ann.cookies)]
    got = studio.entry(ann, eid)
    assert got["last_remake"]["state"] == "dropped" and got["last_remake"]["keys"] == [other]
    assert "held" not in studio.ui.queue.get(eid).payload or not studio.ui.queue.get(eid).payload["held"]
    studio.renders.go.set()


def test_a_held_retake_that_cannot_be_paid_for_says_so(studio):  # noqa: F811
    """m2: a part made again that waited, then found the allowance spent, tells the person on the book's row."""
    ann, ann_p = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    eid, keys = made(studio, ann, **paid())
    studio.renders.go.clear()
    first, second = keys[ODYSSEY[1][0]], keys[ODYSSEY[0][0]]
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [first], "confirm_cost": True})
    assert r.status_code == 202 and r.json()["after_remake"] is False
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [second], "confirm_cost": True})
    assert r.status_code == 202 and r.json()["after_remake"] is True
    left = studio.ui.ledger.left(ann_p)
    studio.ui.ledger.settle(studio.ui.ledger.reserve(ann_p, left, "elsewhere"), left)
    studio.renders.go.set()
    until(lambda: remakes_of(studio, eid) == [] and (studio.entry(ann, eid)["last_remake"] or {}).get("state"))
    got = studio.entry(ann, eid)["last_remake"]
    assert got["state"] == "unpaid" and got["keys"] == [second]


def test_a_book_is_queued_once_by_a_remake(studio, clock):  # noqa: F811
    """m5: a held book's start that runs again (after a rolled-back confirm) does not queue the book twice."""
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] == "running")
    r = studio.ui.remakes._items[pending["id"]]
    studio.ui.remakes._queue_book(r, r["books"][0], False)
    assert len(remakes_of(studio, eid)) == 1
    studio.renders.go.set()


def test_a_wildcard_entry_remakes_the_parts_it_matches(studio):  # noqa: F811
    """M5: "Telemach*" is read for Telemachus (the lexicon keeps any ending), so its save re-makes those parts."""
    ann, ann_p = studio.guest()
    eid, keys = made(studio, ann)
    [t] = remake.touched(studio.ui, ann_p.id, "Telemach*")
    assert sorted(t["keys"]) == sorted(keys[s] for s in (ODYSSEY[0][1], ODYSSEY[2][0]))
    assert remake.touched(studio.ui, ann_p.id, "Telem") == []  # no star: the whole word only


def test_a_retake_during_a_fresh_render_of_the_book_waits(studio):  # noqa: F811
    """The re-review's unchecked case: a new render of the same book shares the finished one's journal, so a part
    made again waits for it too."""
    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    fresh = studio.queued(ann, book=bid)
    until(lambda: studio.entry(ann, fresh["id"])["state"] == "running")
    other = keys[ODYSSEY[1][0]]
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [other]})
    assert r.status_code == 202 and r.json()["after_remake"] is True
    assert remakes_of(studio, eid) == []
    studio.renders.go.set()
    until(lambda: studio.entry(ann, fresh["id"])["state"] == "done")

    def retaken():  # the held part is made again once the new render ended
        j = Journal(work_of(studio, eid))
        try:
            return j.meta(f"retake_{other}") == 1
        finally:
            j.close()
    until(retaken)
    until(lambda: remakes_of(studio, eid) == [])


# ---- the 2026-12-02 re-review, round 2 ----------------------------------------------------------------------------

def _pair(tmp_path, folder, old=(b"old1", b"old2"), new=(b"new1", b"new2")):
    """A re-make's new output in work/ and the book's in audiobooks/: an m4b, or a folder of two mp3s."""
    work, books = tmp_path / "work", tmp_path / "audiobooks"
    work.mkdir(exist_ok=True)
    books.mkdir(exist_ok=True)
    n, d = work / "Tale.m4b", books / "Tale.m4b"
    if folder:
        n, d = work / "Tale", books / "Tale"
        n.mkdir()
        d.mkdir()
        for i, (o, w) in enumerate(zip(old, new, strict=True)):
            (d / f"{i + 1:02d}.mp3").write_bytes(o)
            (n / f"{i + 1:02d}.mp3").write_bytes(w)
    else:
        n.write_bytes(b"".join(new))
        d.write_bytes(b"".join(old))
    return work, books, n, d


def _restart_from(studio, text, *clients):  # noqa: F811
    """The server killed, then started on queue.json as ``text``: what the disk held at the moment of the crash."""
    from starlette.testclient import TestClient
    from test_ui_v2_jobs import BASE

    saved = studio.ui.data_dir / "queue.json"
    studio.ui.queue.stop()
    saved.write_text(text, encoding="utf-8")
    studio.app, studio.owner = studio.make()
    return [TestClient(studio.app, base_url=BASE, follow_redirects=False, cookies=c.cookies) for c in clients]


def test_a_crash_right_after_the_new_file_lands_keeps_the_book(studio, clock, tmp_path, monkeypatch):  # noqa: F811
    """R1: killed between the rename and the next save of queue.json, the book comes back with the new file as its
    download and one row: the restart finishes the re-make's end."""
    from pathlib import Path

    from folivox.ui import outputs

    monkeypatch.setenv("FOLIVOX_WORK_DIR", str(tmp_path / "work"))
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    where = studio.ui.queue.get(eid).payload["output"]["path"]
    Path(where).write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output=_rec(where))
    studio.ui.queue.save()
    cross_device(monkeypatch, (tmp_path / "work").resolve(), (tmp_path / "audiobooks").resolve())
    saved = studio.ui.data_dir / "queue.json"
    snap = {}
    real = outputs.replace

    def landed(n, d):
        real(n, d)
        snap["q"] = saved.read_text(encoding="utf-8")  # the power goes here

    monkeypatch.setattr(outputs, "replace", landed)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] in ("done", "error"))
    until(lambda: remakes_of(studio, eid) == [])
    (ann,) = _restart_from(studio, snap["q"], ann)
    until(lambda: [j["id"] for j in ann.get("/api/v2/jobs").json()["jobs"]] == [eid])  # finished in the background (T5)
    assert studio.entry(ann, eid)["missing"] is False
    r = ann.get(f"/api/v2/jobs/{eid}/download")
    assert r.status_code == 200 and r.content == b"m4b"
    studio.renders.go.set()


def test_the_new_record_is_saved_as_soon_as_the_file_lands(studio, clock):  # noqa: F811
    """R1: queue.json has the book's new record before the re-make's end goes on (the plan, the hooks)."""
    import json
    from pathlib import Path

    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    where = studio.ui.queue.get(eid).payload["output"]["path"]
    Path(where).write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output=_rec(where))
    studio.ui.queue.save()
    saved = studio.ui.data_dir / "queue.json"
    seen = {}
    studio.ui.remake_ended.insert(0, lambda e, o: seen.setdefault("q", json.loads(saved.read_text(encoding="utf-8"))))
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] == "done")
    [book] = [e for e in seen["q"]["ended"] if e["id"] == eid]
    assert book["payload"]["output"]["bytes"] == len(b"m4b")


@pytest.mark.parametrize("folder", [False, True])
def test_the_startup_sweeps_what_a_crash_left_beside_a_book(studio, folder):  # noqa: F811
    """R1, R4, R9: hidden temps beside a book go at startup; an mp3 folder swapped out but not back is restored."""
    import shutil
    from pathlib import Path

    from test_ui_v2_jobs import restarted

    ann, _ = studio.guest()
    eid, _ = made(studio, ann, **({"options": {"mp3": True}} if folder else {}))
    dest = Path(studio.ui.queue.get(eid).payload["output"]["path"])
    assert dest.is_dir() == folder
    new, old = dest.with_name(f".{dest.name}.new"), dest.with_name(f".{dest.name}.old")
    if folder:
        shutil.copytree(dest, new)
        dest.rename(old)  # the power went between the two renames
    else:
        new.write_bytes(b"half")
    (ann,) = restarted(studio, ann)
    assert sorted(p.name for p in dest.parent.iterdir() if p.name.startswith(f".{dest.name}")) == []
    assert dest.exists() and studio.entry(ann, eid)["missing"] is False


def test_cancel_stops_a_held_book_while_another_book_still_stops(studio, clock, monkeypatch):  # noqa: F811
    """R2: Cancel re-making with one book's render still stopping: the other book, held, is never queued."""
    ann, _ = studio.guest()
    eid_a, _ = made(studio, ann)
    eid_b, keys_b = made(studio, ann, text=TALE.replace("Tell me", "Sing to me"), name="Tale2.txt")
    bid_a = studio.ui.queue.get(eid_a).book_id
    studio.renders.go.clear()
    assert ann.post(f"/api/v2/jobs/{eid_b}/retake", json={"keys": [keys_b[ODYSSEY[1][0]]]}).status_code == 202
    pending = respell(ann, bid_a, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    r = studio.ui.remakes._items[pending["id"]]
    assert r["held"] == {eid_b}
    asked = []
    monkeypatch.setattr(studio.ui.queue, "cancel", lambda i: asked.append(i))  # A's render has not stopped yet
    assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200
    n0 = len(remakes_of(studio, eid_b))
    b = next(b for b in r["books"] if b["entry_id"] == eid_b)
    studio.ui.remakes._queue_book(r, b, False)  # B's retake ends now: run_waiting(B)
    assert asked and len(remakes_of(studio, eid_b)) == n0
    monkeypatch.undo()
    studio.renders.go.set()


@pytest.mark.parametrize("folder", [False, True])
def test_a_copy_the_disk_could_not_sync_never_replaces_the_book(tmp_path, monkeypatch, folder):
    """R3: fsync's error is the disk saying it could not write the copy: the book stays as it was."""
    import errno
    import os

    from folivox.ui import outputs

    work, books, new, dest = _pair(tmp_path, folder)
    cross_device(monkeypatch, work.resolve(), books.resolve())

    def eio(fd):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(os, "fsync", eio)
    with pytest.raises(OSError):
        outputs.replace(new, dest)
    assert ((dest / "01.mp3") if folder else dest).read_bytes() == (b"old1" if folder else b"old1old2")
    assert sorted(p.name for p in books.iterdir()) == [dest.name] and new.exists()


def test_a_folder_swap_cut_short_is_put_right_by_the_next(tmp_path):
    """R4: the power went between the two renames of an mp3 folder; the next replace restores, then lands."""
    import os
    import shutil

    from folivox.ui import outputs

    work, books, new, dest = _pair(tmp_path, True)
    shutil.copytree(new, dest.with_name(f".{dest.name}.new"))
    os.replace(dest, dest.with_name(f".{dest.name}.old"))
    outputs.sweep(dest)
    assert sorted(p.name for p in books.iterdir()) == ["Tale"] and (dest / "01.mp3").read_bytes() == b"old1"
    os.replace(dest, dest.with_name(f".{dest.name}.old"))  # cut short again, and this time a re-make comes next
    newer = work / "Tale2"
    newer.mkdir()
    (newer / "01.mp3").write_bytes(b"newer")
    outputs.replace(newer, dest)
    assert sorted(p.name for p in books.iterdir()) == ["Tale"] and sorted(p.name for p in dest.iterdir()) == ["01.mp3"]


def test_a_zip_on_its_way_during_a_swap_is_one_version(tmp_path, monkeypatch):
    """R5: an mp3 book's zip being sent while a re-make lands is all the old chapters."""
    import io
    import zipfile

    from folivox.ui import outputs
    from folivox.ui.app import _zip_stream

    work, books, new, dest = _pair(tmp_path, True)
    cross_device(monkeypatch, work.resolve(), books.resolve())
    gen = _zip_stream(sorted(dest.glob("*.mp3")))
    out = [next(gen)]  # the download has begun
    outputs.replace(new, dest)
    out.extend(gen)
    z = zipfile.ZipFile(io.BytesIO(b"".join(out)))
    assert {n: z.read(n) for n in z.namelist()} == {"01.mp3": b"old1", "02.mp3": b"old2"}


@pytest.mark.parametrize("lands", [True, False])
def test_a_remakes_chapters_are_delivered_only_once_it_is_the_book(studio, clock, monkeypatch, lands):  # noqa: F811
    """R6: a re-make writes its delivery chapters aside; they replace the delivered ones only when its file became the
    book, and go when it did not."""
    import errno
    import json

    from folivox.ui import outputs

    ann, _ = studio.guest(deliver_abs=True)
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    real = studio.renders.outboxes[-1]
    assert real is not None
    real.mkdir(parents=True, exist_ok=True)
    (real / "001 - Chapter 1.m4a").write_bytes(b"old")
    (real / "book.json").write_text(json.dumps({"done": True, "chapters": [{"n": 1, "file": "001 - Chapter 1.m4a"}]}))
    if not lands:
        def exdev(new, dest):
            raise OSError(errno.EXDEV, "Invalid cross-device link", str(new))
        monkeypatch.setattr(outputs, "replace", exdev)
    studio.renders.go.clear()
    seen = len(studio.renders.seen)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: len(studio.renders.seen) > seen)
    staged = studio.renders.outboxes[-1]
    assert staged is not None and staged != real
    staged.mkdir(parents=True, exist_ok=True)
    (staged / "001 - Chapter 1.m4a").write_bytes(b"new")
    (staged / "book.json").write_text(json.dumps({"done": True, "chapters": [{"n": 1, "file": "001 - Chapter 1.m4a"}],
                                                   "title": "new"}))
    studio.renders.go.set()
    until(lambda: strip(ann, pending["id"])["state"] in ("done", "error"))
    until(lambda: remakes_of(studio, eid) == [])
    assert (real / "001 - Chapter 1.m4a").read_bytes() == (b"new" if lands else b"old")
    assert json.loads((real / "book.json").read_text()).get("title") == ("new" if lands else None)
    assert not staged.exists()


def test_a_retake_waits_for_one_on_another_entry_of_the_same_journal(studio):  # noqa: F811
    """R7: the book made again keeps its journal, so its two entries share one: a part made again on one waits while
    one on the other runs."""
    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    r = ann.post(f"/api/v2/jobs/{eid}/again", json={})
    assert r.status_code in (200, 202), r.text
    eid2 = r.json()["id"]
    until(lambda: studio.entry(ann, eid2)["state"] == "done")
    assert work_of(studio, eid) == studio.ui.queue.get(eid2).payload.get("work_dir")
    studio.renders.go.clear()
    k = keys[ODYSSEY[1][0]]
    assert ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [k]}).json()["after_remake"] is False
    assert ann.post(f"/api/v2/jobs/{eid2}/retake", json={"keys": [k]}).json()["after_remake"] is True
    live = [e for e in studio.ui.queue.entries(None) if e.payload.get("remake_of") in (eid, eid2)
            and e.state in ("waiting", "running")]
    assert len(live) == 1
    studio.renders.go.set()
    until(lambda: remakes_of(studio, eid) == [] and remakes_of(studio, eid2) == [])


# ---- the 2026-12-02 re-review, round 3 ----------------------------------------------------------------------------

def test_a_crash_after_the_book_took_the_remake_keeps_it_done(studio, clock, tmp_path, monkeypatch):  # noqa: F811
    """T1: killed after the book took the re-make's file (saved) and before the re-make's end was saved, the restart
    knows it was taken: the re-make stays done, its plan is kept, and the book keeps one row."""
    import json
    import shutil
    import sqlite3
    from pathlib import Path

    from folivox.journal import Journal
    from folivox.ui import listen

    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    where = studio.ui.queue.get(eid).payload["output"]["path"]
    Path(where).write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output=_rec(where))
    studio.ui.queue.save()
    work = Path(work_of(studio, eid))
    saved = studio.ui.data_dir / "queue.json"
    snap = {}
    real = listen.journal_of
    jsnap = tmp_path / "jsnap"

    def spy(w):  # put_plan_back opens the journal: adopt's save is on disk, the re-make's end not yet
        if "q" not in snap and saved.is_file():
            q = json.loads(saved.read_text(encoding="utf-8"))
            book = [e for e in q.get("ended", []) if e["id"] == eid]
            rem = [e for e in q.get("ended", []) if e["payload"].get("remake_of") == eid]
            if book and book[0]["payload"]["output"]["bytes"] == len(b"m4b") and rem:
                snap["q"] = saved.read_text(encoding="utf-8")
                jsnap.mkdir()
                for f in work.iterdir():
                    if f.is_file() and f.name.startswith("journal"):
                        shutil.copy2(f, jsnap / f.name)
                db = sqlite3.connect(work / "journal.sqlite")
                snap["meta"] = [k for (k,) in db.execute("SELECT key FROM meta WHERE key LIKE 'plan_before_%'")]
                db.close()
        return real(w)

    monkeypatch.setattr(listen, "journal_of", spy)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] in ("done", "error"))
    until(lambda: remakes_of(studio, eid) == [])
    monkeypatch.setattr(listen, "journal_of", real)
    assert "q" in snap and snap["meta"]
    restored = []
    real_restore = Journal.restore_plan
    monkeypatch.setattr(Journal, "restore_plan",
                        lambda self, rows: (restored.append(len(rows)), real_restore(self, rows)))
    studio.ui.queue.stop()
    for f in jsnap.iterdir():
        shutil.copy2(f, work / f.name)
    (ann,) = _restart_from(studio, snap["q"], ann)
    until(lambda: [j["id"] for j in ann.get("/api/v2/jobs").json()["jobs"]] == [eid])
    got = studio.entry(ann, eid)
    assert got["missing"] is False and got["last_remake"] is None and restored == []
    assert ann.get(f"/api/v2/jobs/{eid}/download").content == b"m4b"
    studio.renders.go.set()


def test_a_whole_remake_left_beside_the_book_lands_at_the_restart(studio, clock, monkeypatch):  # noqa: F811
    """T2: on one volume the re-make is moved beside the book as .<name>.new, then renamed; a crash between the two
    leaves its one copy there. The restart lands it, not sweeps it."""
    from pathlib import Path

    from folivox.ui import outputs

    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    where = Path(studio.ui.queue.get(eid).payload["output"]["path"])
    where.write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output=_rec(where))
    studio.ui.queue.save()
    saved = studio.ui.data_dir / "queue.json"
    snap = {}
    real_replace = os_replace = __import__("os").replace

    def moved_then_crash(new, dest):
        os_replace(new, dest.with_name(f".{dest.name}.new"))  # the first rename ...
        snap["q"] = saved.read_text(encoding="utf-8")  # ... and the power goes
        raise OSError("the power went")

    monkeypatch.setattr(outputs, "replace", moved_then_crash)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] in ("done", "error"))
    until(lambda: remakes_of(studio, eid) == [])
    monkeypatch.undo()
    assert real_replace is os_replace
    where.with_name(f".{where.name}.new").write_bytes(b"m4b")  # as the crash left it: the re-make's one copy
    where.write_bytes(b"old book")
    (ann,) = _restart_from(studio, snap["q"], ann)
    until(lambda: [j["id"] for j in ann.get("/api/v2/jobs").json()["jobs"]] == [eid])
    assert where.read_bytes() == b"m4b" and not where.with_name(f".{where.name}.new").exists()
    assert studio.entry(ann, eid)["last_remake"] is None and studio.entry(ann, eid)["missing"] is False
    studio.renders.go.set()


def test_the_sweep_covers_a_book_an_uploader_moved(tmp_path, monkeypatch):
    """T3: a book moved by an uploader (FOLIVOX_MOVED_OUTPUTS) has its temps swept where it now is."""
    import os

    from folivox.ui import outputs

    work, books, new, dest = _pair(tmp_path, False)
    rec = outputs.record(dest, None, None, 0.0)
    moved = tmp_path / "moved"
    moved.mkdir()
    os.replace(dest, moved / dest.name)
    (moved / f".{dest.name}.new").write_bytes(b"ha")
    monkeypatch.setenv(outputs.MOVED_ENV, str(moved))
    outputs.sweep_record(rec)
    assert sorted(p.name for p in moved.iterdir()) == [dest.name]


def test_a_cancel_too_late_for_one_book_reads_cancelled(studio, clock, monkeypatch):  # noqa: F811
    """T4: Cancel re-making came too late for the live book, which finished; the held one was never made again, so
    the re-make reads cancelled, never done."""
    from types import SimpleNamespace

    ann, _ = studio.guest()
    eid_a, _ = made(studio, ann)
    eid_b, keys_b = made(studio, ann, text=TALE.replace("Tell me", "Sing to me"), name="Tale2.txt")
    bid_a = studio.ui.queue.get(eid_a).book_id
    studio.renders.go.clear()
    assert ann.post(f"/api/v2/jobs/{eid_b}/retake", json={"keys": [keys_b[ODYSSEY[1][0]]]}).status_code == 202
    pending = respell(ann, bid_a, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    r = studio.ui.remakes._items[pending["id"]]
    [live] = list(r["entries"])
    monkeypatch.setattr(studio.ui.queue, "cancel", lambda i: None)  # A's stop arrives after its last stop point
    assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200
    monkeypatch.undo()
    studio.ui.remakes._entry_ended(SimpleNamespace(id=live, state="done"), "done")
    assert r["state"] == "cancelled"
    studio.renders.go.set()


def test_a_second_cancel_keeps_the_held_book_dropped(studio, clock, monkeypatch):  # noqa: F811
    """PA1 (round 5, V1): Cancel pressed again while the live book still runs finds nothing held; the book the first
    press dropped is still never made again, so the re-make still reads cancelled, never done."""
    from types import SimpleNamespace

    ann, _ = studio.guest()
    eid_a, _ = made(studio, ann)
    eid_b, keys_b = made(studio, ann, text=TALE.replace("Tell me", "Sing to me"), name="Tale2.txt")
    bid_a = studio.ui.queue.get(eid_a).book_id
    studio.renders.go.clear()
    assert ann.post(f"/api/v2/jobs/{eid_b}/retake", json={"keys": [keys_b[ODYSSEY[1][0]]]}).status_code == 202
    pending = respell(ann, bid_a, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    r = studio.ui.remakes._items[pending["id"]]
    [live] = list(r["entries"])
    assert r["held"]
    real_cancel = studio.ui.queue.cancel
    monkeypatch.setattr(studio.ui.queue, "cancel", lambda i: None)  # A's stop arrives after its last stop point
    assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200
    assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200  # the strip still offers Cancel
    monkeypatch.setattr(studio.ui.queue, "cancel", real_cancel)
    studio.ui.remakes._entry_ended(SimpleNamespace(id=live, state="done"), "done")
    assert r["state"] == "cancelled"
    studio.renders.go.set()


def test_the_restart_answers_before_it_finishes_a_remake(studio, clock, monkeypatch):  # noqa: F811
    """T5: a re-make left unfinished by a crash is finished in the background: the studio answers at once, and the
    book says it is finishing a re-make until it is done."""
    import threading
    from pathlib import Path

    from folivox.ui import outputs

    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    where = Path(studio.ui.queue.get(eid).payload["output"]["path"])
    where.write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output=_rec(where))
    studio.ui.queue.save()
    saved = studio.ui.data_dir / "queue.json"
    snap = {}
    real = outputs.replace

    def crash(new, dest):
        snap["q"] = saved.read_text(encoding="utf-8")
        raise OSError("the power went before the file moved")

    monkeypatch.setattr(outputs, "replace", crash)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] in ("done", "error"))
    until(lambda: remakes_of(studio, eid) == [])
    work_file = Path(work_of(studio, eid)) / "remake" / where.name
    work_file.parent.mkdir(parents=True, exist_ok=True)
    work_file.write_bytes(b"m4b")  # as the crash left it: the re-make whole in the work dir
    gate = threading.Event()

    def slow(new, dest):  # a copy across volumes takes its time
        gate.wait(10)
        real(new, dest)

    monkeypatch.setattr(outputs, "replace", slow)
    started = {}
    t = threading.Thread(target=lambda: started.setdefault("c", _restart_from(studio, snap["q"], ann)))
    t.start()
    t.join(3)
    try:
        assert not t.is_alive(), "the studio waited for the re-make to finish"
        (ann,) = started["c"]
        assert studio.entry(ann, eid)["finishing_remake"] is True
    finally:
        gate.set()
        t.join(10)
    until(lambda: studio.entry(ann, eid)["finishing_remake"] is False)
    assert where.read_bytes() == b"m4b" and studio.entry(ann, eid)["last_remake"] is None
    studio.renders.go.set()


# ---- the 2026-12-02 re-review, round 4 ----------------------------------------------------------------------------

def _book(studio, ann):  # noqa: F811
    """A finished book whose file is "old book", recorded and saved: (entry id, keys, book id, its path)."""
    from pathlib import Path

    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    where = Path(studio.ui.queue.get(eid).payload["output"]["path"])
    where.write_bytes(b"old book")
    studio.ui.queue.update_payload(studio.ui.queue.get(eid), output=_rec(where))
    studio.ui.queue.save()
    return eid, keys, bid, where


def _held_landing(monkeypatch):
    """outputs.replace held at a gate, as a copy across volumes takes its time: (gate, entered)."""
    import threading

    from folivox.ui import outputs

    real = outputs.replace
    gate, entered = threading.Event(), threading.Event()

    def slow(new, dest):
        entered.set()
        gate.wait(10)
        real(new, dest)

    monkeypatch.setattr(outputs, "replace", slow)
    return gate, entered


def test_a_cancel_after_the_book_was_remade_reads_done(studio, clock, monkeypatch):  # noqa: F811
    """U1: Cancel came while the finished re-make was landing; nothing was dropped and the book was re-made, so the
    re-make reads done, and Try again has nothing to make again (no second charge)."""
    ann, _ = studio.guest()
    eid, _, bid, where = _book(studio, ann)
    gate, entered = _held_landing(monkeypatch)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(entered.is_set)
    try:
        assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200
    finally:
        gate.set()
    until(lambda: strip(ann, pending["id"])["state"] not in ("waiting", "running"))
    until(lambda: remakes_of(studio, eid) == [])
    assert strip(ann, pending["id"])["state"] == "done" and where.read_bytes() == b"m4b"
    seen = len(studio.renders.seen)
    assert ann.post(f"/api/v2/remakes/{pending['id']}/confirm").status_code != 200
    assert remakes_of(studio, eid) == [] and len(studio.renders.seen) == seen


def test_a_failed_delivery_never_undoes_a_book_that_changed(studio, clock, monkeypatch):  # noqa: F811
    """U2: the book took the re-make, then its chapters could not be delivered (the share is full): the re-make stays
    done with its plan, the chapters stay aside, and a later try delivers them."""
    import errno
    import json

    from folivox.ui import remake_fold

    ann, _ = studio.guest(deliver_abs=True)
    eid, _, bid, where = _book(studio, ann)
    real_box = studio.renders.outboxes[-1]
    real_box.mkdir(parents=True, exist_ok=True)
    (real_box / "001 - Chapter 1.m4a").write_bytes(b"old")
    listing = {"done": True, "chapters": [{"n": 1, "file": "001 - Chapter 1.m4a"}]}
    (real_box / "book.json").write_text(json.dumps(listing))
    real_deliver = remake_fold.deliver_staged

    def full(staged, folder):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(remake_fold, "deliver_staged", full)
    restored = []
    real_restore = Journal.restore_plan
    monkeypatch.setattr(Journal, "restore_plan",
                        lambda self, rows: (restored.append(len(rows)), real_restore(self, rows)))
    studio.renders.go.clear()
    seen = len(studio.renders.seen)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: len(studio.renders.seen) > seen)
    staged = studio.renders.outboxes[-1]
    staged.mkdir(parents=True, exist_ok=True)
    (staged / "001 - Chapter 1.m4a").write_bytes(b"new")
    (staged / "book.json").write_text(json.dumps(listing))
    studio.renders.go.set()
    until(lambda: remakes_of(studio, eid) == [])
    until(lambda: strip(ann, pending["id"])["state"] not in ("waiting", "running"))
    assert strip(ann, pending["id"])["state"] == "done" and studio.entry(ann, eid)["last_remake"] is None
    assert restored == [] and where.read_bytes() == b"m4b" and staged.is_dir()
    assert (real_box / "001 - Chapter 1.m4a").read_bytes() == b"old"
    monkeypatch.setattr(remake_fold, "deliver_staged", real_deliver)  # the share has room again
    studio.ui.retry_deliveries()
    assert (real_box / "001 - Chapter 1.m4a").read_bytes() == b"new" and not staged.exists()
    assert not studio.ui.queue.get(eid).payload.get("delivery")


def _left_over(studio, ann, monkeypatch):  # noqa: F811
    """A re-make that ended whole in the work dir, then the power went before its end was saved: queue.json then."""
    from pathlib import Path

    from folivox.ui import outputs

    eid, keys, bid, where = _book(studio, ann)
    saved = studio.ui.data_dir / "queue.json"
    snap = {}
    real = outputs.replace

    def crash(new, dest):
        snap["q"] = saved.read_text(encoding="utf-8")
        raise OSError("the power went before the file moved")

    monkeypatch.setattr(outputs, "replace", crash)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock_now = studio.ui.remakes.clock
    clock_now.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] in ("done", "error"))
    until(lambda: remakes_of(studio, eid) == [])
    monkeypatch.setattr(outputs, "replace", real)
    work_file = Path(work_of(studio, eid)) / "remake" / where.name
    work_file.parent.mkdir(parents=True, exist_ok=True)
    work_file.write_bytes(b"m4b")
    return eid, keys, where, snap["q"]


def test_make_again_waits_for_a_remake_a_restart_is_finishing(studio, clock, monkeypatch):  # noqa: F811
    """U3: the book made again shares the journal the restart is still finishing a re-make in: it waits for it."""
    import time

    ann, _ = studio.guest()
    eid, _, where, crashed = _left_over(studio, ann, monkeypatch)
    gate, entered = _held_landing(monkeypatch)
    studio.renders.go.clear()
    (ann,) = _restart_from(studio, crashed, ann)
    until(entered.is_set)
    seen = len(studio.renders.seen)
    try:
        r = ann.post(f"/api/v2/jobs/{eid}/again", json={})
        assert r.status_code in (200, 202), r.text
        time.sleep(0.6)
        assert len(studio.renders.seen) == seen  # held while the re-make is finished
    finally:
        gate.set()
    until(lambda: len(studio.renders.seen) > seen)  # then it runs
    studio.renders.go.set()
    until(lambda: studio.entry(ann, r.json()["id"])["state"] == "done")


def test_a_retake_waits_while_a_finished_remake_is_wrapped_up(studio, clock, monkeypatch):  # noqa: F811
    """U4: the re-make's render has ended and its file is landing: a part made again now waits for that to end."""
    ann, _ = studio.guest()
    eid, keys, bid, where = _book(studio, ann)
    gate, entered = _held_landing(monkeypatch)
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(entered.is_set)
    try:
        r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [keys[ODYSSEY[1][0]]]})
        assert r.status_code == 202 and r.json()["after_remake"] is True
        assert [e.state for e in remakes_of(studio, eid)] == ["done"]
    finally:
        gate.set()
    until(lambda: strip(ann, pending["id"])["state"] == "done")
    until(lambda: remakes_of(studio, eid) == [])


def test_the_moved_books_are_swept_after_the_studio_answers(studio, tmp_path, monkeypatch):  # noqa: F811
    """U5: looking for each book in the uploader's folders can take seconds on a share: it runs in the background."""
    import threading

    from folivox.ui import outputs

    ann, _ = studio.guest()
    made(studio, ann)
    moved = tmp_path / "moved"
    moved.mkdir()
    monkeypatch.setenv(outputs.MOVED_ENV, str(moved))
    gate, swept = threading.Event(), threading.Event()
    real = outputs.sweep_record

    def slow(rec):
        gate.wait(10)
        real(rec)
        swept.set()

    monkeypatch.setattr(outputs, "sweep_record", slow)
    started = {}
    t = threading.Thread(target=lambda: started.setdefault("c", _restart_from(
        studio, (studio.ui.data_dir / "queue.json").read_text(encoding="utf-8"), ann)))
    t.start()
    t.join(3)
    try:
        assert not t.is_alive(), "the studio waited for the uploader's folders"
    finally:
        gate.set()
        t.join(10)
    until(swept.is_set)


def test_the_moved_folder_sweep_holds_a_remake_of_the_book_it_sweeps(studio, clock, tmp_path, monkeypatch):  # noqa: F811
    """PA2 (round 5, V2): the sweep beside books an uploader moved runs in the background once the studio answers.
    A re-make of the book it is sweeping waits for it, as for any change of the book, rather than landing while
    the sweep clears the file beside the book that the re-make is about to move in."""
    import threading

    from folivox.ui import outputs

    ann, _ = studio.guest()
    eid, _, bid, where = _book(studio, ann)
    moved = tmp_path / "moved"
    moved.mkdir()
    monkeypatch.setenv(outputs.MOVED_ENV, str(moved))
    sweeping, gate, swept, landing = threading.Event(), threading.Event(), threading.Event(), threading.Event()
    real_sweep, real_swap = outputs.sweep_record, outputs._swap

    def gated(rec):  # the background sweep has reached this book and takes its time (a share, many moved books)
        sweeping.set()
        gate.wait(10)
        real_sweep(rec)
        swept.set()

    def swap(tmp, dest):  # the re-make's file is beside the book: the sweep, if it runs now, clears it
        landing.set()
        gate.set()
        swept.wait(10)
        real_swap(tmp, dest)

    monkeypatch.setattr(outputs, "sweep_record", gated)
    monkeypatch.setattr(outputs, "_swap", swap)
    (ann,) = _restart_from(studio, (studio.ui.data_dir / "queue.json").read_text(encoding="utf-8"), ann)
    assert sweeping.wait(10)
    studio.ui.remakes.clock = clock
    pending = respell(ann, bid, "tel-em-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    r = studio.ui.remakes._items[pending["id"]]
    until(lambda: landing.is_set() or eid in r["held"])  # it landed meanwhile, or it waits for the sweep
    gate.set()
    until(lambda: strip(ann, pending["id"])["state"] not in ("soon", "waiting", "running"), timeout=10)
    assert strip(ann, pending["id"])["state"] == "done"
    assert where.read_bytes() != b"old book"
    assert (studio.entry(ann, eid).get("last_remake") or {}).get("state") is None


def test_the_automatic_remake_keeps_the_jobs_own_checks_and_aids(studio, clock):  # noqa: F811
    """The automatic re-make reads as the rest of the book: the job's own tries, strictness and reading aids, not what
    the book saves now."""
    studio.renders.go.set()
    r = studio.owner.post("/api/v2/books", files={"file": ("Tale.txt", TALE.encode())}, headers=OWNER)
    bid = r.json()["book_id"]
    studio.owner.put(f"/api/v2/books/{bid}/settings", json={"takes": 6, "qa_level": "high", "stress": "all"},
                     headers=OWNER)
    e = studio.queued(studio.owner, OWNER, book=bid)
    until(lambda: studio.entry(studio.owner, e["id"], OWNER)["state"] == "done")
    journaled(studio.ui.queue.get(e["id"]).payload["work_dir"], ODYSSEY)
    studio.owner.put(f"/api/v2/books/{bid}/settings", json={"takes": 2, "qa_level": "low", "stress": "none"},
                     headers=OWNER)
    respell(studio.owner, bid, "tel-em-uh-kus", headers=OWNER)
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, e["id"])
    o = new.payload["options"]
    assert (o["takes"], o["qa_level"], o["stress"]) == (6, "high", "all")
