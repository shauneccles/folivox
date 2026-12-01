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
