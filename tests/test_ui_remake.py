"""The automatic re-make (Wave 2, owner decision Q3): which parts a respelling touches, then the settle, supersede,
undo, cancel and a paid reader's ask. Text: The Odyssey, after Butler's translation (public domain)."""
from __future__ import annotations

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")

from test_ui_v2_jobs import OWNER, PAID_USD, paid, studio, until  # noqa: E402, F401

from folivox.journal import Journal, Take  # noqa: E402
from folivox.text.chunk import Chunk  # noqa: E402
from folivox.ui import remake  # noqa: E402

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
    assert pending["state"] == "ask" and pending["usd"] > 0 and pending["reader"]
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
    assert got["problems"][0]["code"] == "confirm_cost" and got["usd"] > 0 and got["reader"]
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
