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
    pending = respell(ann, bid, "tel-EM-uh-kus")
    assert pending["state"] == "soon" and pending["due"] == clock.now + remake.SETTLE_SECONDS
    assert pending["books"] == [{"title": "Tale", "parts": 2, "entry_id": eid}]
    clock.now += 9
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    clock.now += 1
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    assert new.payload["remake"] == {"word": "Telemachus", "say": "tel-EM-uh-kus", "parts": 2}
    assert new.payload["chapters"] == studio.ui.queue.get(eid).payload["chapters"]
    until(lambda: strip(ann, pending["id"])["state"] == "done")
    assert remakes_of(studio, eid) == []  # done: the book keeps one row


def test_three_saves_within_the_settle_make_one_remake(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    for say in ("tel-EM-ah-kus", "tel-EM-uh-kus", "tel-uh-MAH-kus"):
        last = respell(ann, bid, say)
        clock.now += 3
    assert [r["id"] for r in ann.get("/api/v2/remakes").json()["remakes"]] == [last["id"]]
    assert last["before"] == ""  # Undo puts back the way before the first of them
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    assert new.payload["remake"]["say"] == "tel-uh-MAH-kus"
    studio.renders.go.set()


def test_a_second_edit_supersedes_the_running_remake(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, keys = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    studio.renders.go.clear()
    first = respell(ann, bid, "tel-EM-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [running] = remakes_of(studio, eid)
    until(lambda: strip(ann, first["id"])["state"] == "running")
    second = respell(ann, bid, "tel-uh-MAH-kus")
    assert second["again"] is True and second["state"] == "soon"
    until(lambda: studio.ui.queue.get(running.id) is None)  # stopped at the next part, and gone from the list
    assert [r["id"] for r in ann.get("/api/v2/remakes").json()["remakes"]] == [second["id"]]
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    assert new.payload["remake"]["say"] == "tel-uh-MAH-kus"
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
    respell(ann, bid, "tel-EM-ah-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: remakes_of(studio, eid) == [])
    pending = respell(ann, bid, "tel-uh-MAH-kus")
    assert pending["before"] == "tel-EM-ah-kus"
    assert ann.post(f"/api/v2/remakes/{pending['id']}/undo").status_code == 200
    clock.now += 2 * remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    words = ann.get(f"/api/v2/books/{bid}/words?engine=cosyvoice3").json()["words"]
    assert next(w for w in words if w["word"] == "Telemachus")["say"] == "tel-EM-ah-kus"


def test_cancel_leaves_the_book_as_it_was(studio, clock):  # noqa: F811
    from pathlib import Path

    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    out = dict(studio.ui.queue.get(eid).payload["output"])
    before = Path(out["path"]).read_bytes()
    studio.renders.go.clear()
    pending = respell(ann, bid, "tel-EM-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    until(lambda: strip(ann, pending["id"])["state"] == "running")
    assert ann.post(f"/api/v2/remakes/{pending['id']}/cancel").status_code == 200
    until(lambda: strip(ann, pending["id"])["state"] == "cancelled")
    assert remakes_of(studio, eid) == []
    assert studio.ui.queue.get(eid).payload["output"] == out and Path(out["path"]).read_bytes() == before
    words = ann.get(f"/api/v2/books/{bid}/words?engine=cosyvoice3").json()["words"]
    assert next(w for w in words if w["word"] == "Telemachus")["say"] == "tel-EM-uh-kus"
    studio.renders.go.set()
    assert ann.post(f"/api/v2/remakes/{pending['id']}/confirm").status_code == 200  # Try again
    until(lambda: strip(ann, pending["id"])["state"] == "done")


def test_done_replaces_the_download(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    pending = respell(ann, bid, "tel-EM-uh-kus")
    clock.now += remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    [new] = remakes_of(studio, eid)
    until(lambda: strip(ann, pending["id"])["state"] == "done")
    original = studio.ui.queue.get(eid)
    assert original.payload["output"]["at"] == new.payload["output"]["at"]  # the re-make's file is the download
    assert original.job_id == new.job_id
    assert [j["id"] for j in ann.get("/api/v2/jobs").json()["jobs"]] == [eid]
    assert strip(ann, pending["id"])["done"] == 2


def test_a_paid_reader_asks_first(studio, clock):  # noqa: F811
    ann, ann_p = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    eid, _ = made(studio, ann, **paid())
    bid = studio.ui.queue.get(eid).book_id
    pending = respell(ann, bid, "tel-EM-uh-kus")
    assert pending["state"] == "ask" and pending["usd"] > 0 and pending["reader"]
    clock.now += 2 * remake.SETTLE_SECONDS
    studio.ui.remakes.tick()
    assert remakes_of(studio, eid) == []
    left = studio.ui.ledger.left(ann_p)
    assert ann.post(f"/api/v2/remakes/{pending['id']}/confirm").status_code == 200
    [new] = remakes_of(studio, eid)
    assert new.payload["confirm_cost"] is True and new.payload["usd"] == pytest.approx(pending["usd"])
    assert studio.ui.ledger.left(ann_p) < left


REMAKE_ROUTES = [("POST", "/undo"), ("POST", "/cancel"), ("POST", "/confirm")]


@pytest.mark.parametrize("method,suffix", REMAKE_ROUTES)
def test_route_matrix_remakes(studio, clock, method, suffix):  # noqa: F811
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    eid, _ = made(studio, ann)
    pending = respell(ann, studio.ui.queue.get(eid).book_id, "tel-EM-uh-kus")
    assert bob.request(method, f"/api/v2/remakes/{pending['id']}{suffix}").status_code == 404
    assert bob.get("/api/v2/remakes").json() == {"remakes": []}
    assert ann.request(method, f"/api/v2/remakes/nope{suffix}").status_code == 404


def test_a_word_no_book_reads_queues_nothing(studio, clock):  # noqa: F811
    ann, _ = studio.guest()
    eid, _ = made(studio, ann)
    assert respell(ann, studio.ui.queue.get(eid).book_id, "AR-gos", word="Argos") is None
