"""Places to listen to after a render (Wave 2, B1): the name check's and the word check's flags, a part's own take,
Sounds right and a retake. Text: The Odyssey, after Butler's translation (public domain)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")

from test_ui_v2_jobs import OWNER, studio, until  # noqa: E402, F401

from folivox.journal import Journal, Take  # noqa: E402
from folivox.text.chunk import Chunk  # noqa: E402
from folivox.tts import builds  # noqa: E402
from folivox.ui import listen, preflight  # noqa: E402

NAME = "Telemachus sat among the suitors, heavy at heart. He saw the stranger at the gate."
WORD = "Then the goddess went down to the ships and spoke to the swineherd at length."
HEARD = "Then the goddess went down to the ships and spoke to the farmer at length."
TALE = "Chapter 1\n\n" + NAME + "\n\n" + WORD + "\n"


def journaled(work, gone=False):
    """The render's journal: two parts, the first with a name the name check flagged, the second over the word
    check's limit after every retake."""
    j = Journal(work)
    j.set_plan([("Chapter 1", [Chunk(0, NAME, NAME, 0.5), Chunk(1, WORD, WORD, 0.5)])], "voice", "settings")
    j.set_meta(lang="en", qa_threshold=0.08)
    a, b = j.chunks()
    j.record(Take(a.key, 130.0, 0.0, NAME, 1, 1.0))
    j.record(Take(b.key, 9.0, 0.4, HEARD, 3, 1.0))
    for c in (a, b):
        if not gone:
            j.audio_path(c.key).write_bytes(b"fLaC take")
    j.flag_words(a.key, [SimpleNamespace(word="Telemachus", say="tel-em-uh-kus", score=0.42, start=0.1, end=0.9)])
    keys = a.key, b.key
    j.close()
    return keys


def rendered(studio, c, headers=None, gone=False):  # noqa: F811
    """A finished render of the tale, with its journal."""
    studio.renders.go.set()
    e = studio.queued(c, headers, book=studio.book(c, headers, text=TALE))
    until(lambda: studio.entry(c, e["id"], headers)["state"] == "done")
    work = studio.ui.queue.get(e["id"]).payload["work_dir"]
    return e["id"], journaled(work, gone)


def places(c, eid, headers=None):
    r = c.get(f"/api/v2/jobs/{eid}/listen", headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def test_places_in_reading_order_with_minute_and_sentence(studio):  # noqa: F811
    ann, _ = studio.guest()
    eid, (ka, kb) = rendered(studio, ann)
    got = places(ann, eid)
    name, word = got["places"]
    assert (name["kind"], name["key"], name["chapter"], name["minute"]) == ("name", ka, 1, 0)
    assert (name["before"], name["word"]) == ("", "Telemachus")
    assert name["after"] == " sat among the suitors, heavy at heart."
    assert name["say"] == "tel-em-uh-kus" and name["gone"] is False and name["tries"] == 1
    assert name["parts"] == 1  # "Telemachus is read in 1 part of this book."
    assert (word["kind"], word["key"], word["minute"]) == ("word", kb, 2)  # 130 s of the part before it
    assert (word["word"], word["heard"], word["book_word"], word["tries"]) == ("swineherd", "farmer", "swineherd", 3)
    assert word["before"].endswith("spoke to the ") and word["after"].startswith(" at length")
    assert got["owner_details"] is None


def test_sounds_right_hides_a_place(studio):  # noqa: F811
    ann, _ = studio.guest()
    eid, (ka, _) = rendered(studio, ann)
    r = ann.post(f"/api/v2/jobs/{eid}/listen/{ka}", json={"word": "Telemachus"})
    assert r.status_code == 200, r.text
    assert [p["kind"] for p in places(ann, eid)["places"]] == ["word"]


def test_places_of_a_cleaned_work_dir(studio):  # noqa: F811
    ann, _ = studio.guest()
    eid, (ka, kb) = rendered(studio, ann, gone=True)
    got = places(ann, eid)["places"]
    assert [p["gone"] for p in got] == [True, True]
    assert ann.get(f"/api/v2/jobs/{eid}/listen/{ka}/audio").status_code == 404


def test_a_part_is_heard_from_its_own_take(studio):  # noqa: F811
    ann, _ = studio.guest()
    eid, (ka, _) = rendered(studio, ann)
    r = ann.get(f"/api/v2/jobs/{eid}/listen/{ka}/audio")
    assert r.status_code == 200 and r.content == b"fLaC take"
    assert r.headers["cache-control"] == "private, max-age=86400"


def test_owner_details_only_for_the_owner(studio):  # noqa: F811
    ann, _ = studio.guest()
    eid, _ = rendered(studio, ann)
    assert places(ann, eid)["owner_details"] is None
    details = places(studio.owner, eid, OWNER)["owner_details"]
    assert len(details) == 2 and "farmer" in details[1] and "3 takes" in details[1]


LISTEN_ROUTES = [("GET", "/listen"), ("GET", "/listen/{key}/audio"), ("POST", "/listen/{key}"), ("POST", "/retake")]


@pytest.mark.parametrize("method,suffix", LISTEN_ROUTES)
def test_route_matrix_listen(studio, method, suffix):  # noqa: F811
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    eid, (ka, _) = rendered(studio, ann)
    body = {"word": "Telemachus"} if suffix == "/listen/{key}" else {"keys": [ka]} if suffix == "/retake" else None
    r = bob.request(method, f"/api/v2/jobs/{eid}{suffix.format(key=ka)}", json=body)
    assert r.status_code == 404, r.text
    if "{key}" in suffix:
        r = ann.request(method, f"/api/v2/jobs/{eid}{suffix.format(key='not-a-key')}", json=body)
        assert r.status_code == 404, r.text


def test_retake_forgets_the_take_and_moves_its_seed(studio):  # noqa: F811
    ann, _ = studio.guest()
    eid, (ka, kb) = rendered(studio, ann)
    studio.renders.go.clear()  # the retake waits, so its journal is read before it runs
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [kb]})
    assert r.status_code == 202, r.text
    new = r.json()
    assert new["remake_of"] == eid and new["remake"] == {"word": "", "say": "", "parts": 1}
    j = Journal(studio.ui.queue.get(eid).payload["work_dir"])
    try:
        assert j.take(kb) is None and not j.audio_path(kb).exists() and j.take(ka) is not None
        assert j.meta(f"retake_{kb}") == 3  # three takes were tried: the next starts at the fourth seed
    finally:
        j.close()
    studio.renders.go.set()


def test_a_part_of_an_s2_book_is_made_again_only_after_the_licence_is_accepted(studio):  # noqa: F811
    """Review finding 2: an S2 book from before the licence terms (or before the licence changed). Make this part again
    asks for the licence first, and the book keeps every take until then."""
    ann, p = studio.guest(engines=["cosyvoice3", "fish-s2"])
    eid, (ka, kb) = rendered(studio, ann)
    studio.ui.queue.get(eid).payload["engine"] = "fish-s2"  # made with Fish S2 before the terms existed
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [kb]})
    assert r.status_code == 422
    assert [(x["code"], x["fix"]) for x in r.json()["problems"]] == [("terms_needed", "read_terms")]
    j = Journal(studio.ui.queue.get(eid).payload["work_dir"])
    try:
        assert j.take(kb) is not None and j.audio_path(kb).exists()  # nothing forgotten
    finally:
        j.close()
    assert [e for e in studio.ui.queue.entries(None) if e.payload.get("remake_of") == eid] == []
    studio.ui.people.accept_terms(p.id, builds.load().licences["fish-research"])
    studio.renders.go.clear()
    assert ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [kb]}).status_code == 202
    studio.renders.go.set()


def test_a_part_of_a_cast_book_is_made_again_only_with_a_cast_that_can_read_it(studio):  # noqa: F811
    """Review m3: Make this part again checks the cast as the Make did, before any take is forgotten."""
    ann, _ = studio.guest()
    eid, (ka, kb) = rendered(studio, ann)
    entry = studio.ui.queue.get(eid)
    entry.payload["options"]["use_markup"] = True  # made by its cast, whose markup is gone since
    r = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [kb]})
    assert r.status_code == 422, r.text
    assert [(x["code"], x["message"]) for x in r.json()["problems"]] == [("no_cast", preflight.NO_CAST)]
    j = Journal(entry.payload["work_dir"])
    try:
        assert j.take(kb) is not None and j.audio_path(kb).exists()  # nothing forgotten
    finally:
        j.close()
    assert [e for e in studio.ui.queue.entries(None) if e.payload.get("remake_of") == eid] == []


def test_a_held_part_refused_later_is_logged_as_expected_not_as_a_crash(studio, monkeypatch):  # noqa: F811
    """Re-review nit: a part asked while a re-make of its book runs waits for it; when the licence refuses it then (the
    acceptance gone meanwhile), the log says so as a warning, with no traceback, and the book row says it failed."""
    from folivox import diag

    events = []
    real = diag.event
    monkeypatch.setattr(diag, "event", lambda msg, level=20, exc_info=None, **f: (events.append((msg, level, exc_info)),
                                                                              real(msg, level, exc_info, **f)))
    ann, p = studio.guest(engines=["cosyvoice3", "fish-s2"])
    studio.ui.people.accept_terms(p.id, builds.load().licences["fish-research"])
    eid, (ka, kb) = rendered(studio, ann)
    studio.ui.queue.get(eid).payload["engine"] = "fish-s2"
    studio.renders.go.clear()
    first = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [ka]})
    assert first.status_code == 202 and first.json()["after_remake"] is False
    until(lambda: studio.ui.queue.get(first.json()["id"]).state == "running")
    held = ann.post(f"/api/v2/jobs/{eid}/retake", json={"keys": [kb]})
    assert held.status_code == 202 and held.json()["after_remake"] is True
    studio.ui.people.update(p.id, terms={})  # the acceptance gone: a new licence text, say
    studio.renders.go.set()
    until(lambda: any(m.startswith("held re-make not started") for m, _, _ in events))
    [(msg, level, exc_info)] = [e for e in events if e[0].startswith("held re-make not started")]
    assert level == 30 and not exc_info
    until(lambda: (studio.ui.queue.get(eid).payload.get("last_remake") or {}).get("state") == "error")


def test_a_queued_render_of_a_reader_the_guest_may_not_use_never_starts(studio):  # noqa: F811
    """Whatever queues a render, its start checks the licence too (here: a plan queued straight into the queue)."""
    ann, p = studio.guest(engines=["cosyvoice3", "fish-s2"])
    eid, _ = rendered(studio, ann)
    payload = {**studio.ui.queue.get(eid).payload, "engine": "fish-s2"}
    for k in ("output", "work_dir", "remake_of", "remake"):
        payload.pop(k, None)
    new = studio.ui.queue.submit(p.id, "render", "Tale", studio.ui.queue.get(eid).book_id, payload)
    until(lambda: studio.ui.queue.get(new.id).state == "error")
    assert studio.ui.queue.get(new.id).error == preflight.TERMS_NEEDED
    assert studio.renders.seen[-1] != new.id


def test_job_item_counts_places(studio):  # noqa: F811
    ann, _ = studio.guest()
    eid, (ka, _) = rendered(studio, ann)
    assert studio.entry(ann, eid)["listen"] == 2
    ann.post(f"/api/v2/jobs/{eid}/listen/{ka}", json={"word": "Telemachus"})
    assert studio.entry(ann, eid)["listen"] == 1


def test_places_of_a_journal_with_no_flags():
    assert listen.places_of(None, set()) == []


def test_a_name_place_starts_from_the_saved_entry_and_its_list(studio):  # noqa: F811
    """Review I3: the sheet's box holds what is saved for the word (phonemes kept as written) and says where it is
    saved, so a save goes back to that list; a name with nothing saved has no respelling to show."""
    ann, _ = studio.guest()
    eid, _ = rendered(studio, ann)
    bid = studio.ui.queue.get(eid).book_id
    [name, _] = places(ann, eid)["places"]
    assert (name["stored"], name["stored_plain"], name["from"]) == ("", None, None)
    r = ann.put(f"/api/v2/books/{bid}/words/Telemachus", json={"say": "/T EH0 L EH1 M AH0 K AH0 S/ | tel-em-uh-kus",
                                                               "scope": "book"})
    assert r.status_code == 200, r.text
    [name, _] = places(ann, eid)["places"]
    assert name["stored"] == "/T EH0 L EH1 M AH0 K AH0 S/ | tel-em-uh-kus"
    assert (name["stored_plain"], name["from"]) == ("tel-em-uh-kus", "book")


def test_a_part_made_again_keeps_the_jobs_own_reading_aids(studio):  # noqa: F811
    """A part made again reads as the rest of the book: the job's own options, not what the book saves now."""
    ann, _ = studio.guest()
    bid = studio.book(ann, text=TALE)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"stress": "all"}).status_code == 200
    studio.renders.go.set()
    e = studio.queued(ann, book=bid)
    until(lambda: studio.entry(ann, e["id"])["state"] == "done")
    assert studio.ui.queue.get(e["id"]).payload["options"]["stress"] == "all"
    _, kb = journaled(studio.ui.queue.get(e["id"]).payload["work_dir"])
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"stress": "none"}).status_code == 200
    studio.renders.go.clear()
    r = ann.post(f"/api/v2/jobs/{e['id']}/retake", json={"keys": [kb]})
    assert r.status_code == 202, r.text
    assert studio.ui.queue.get(r.json()["id"]).payload["options"]["stress"] == "all"
    studio.renders.go.set()


def test_a_part_made_again_keeps_the_jobs_own_reader_voice_and_speed(studio):  # noqa: F811
    """A part made again reads as the rest of the book: the reader, voice and speed it was made with, whatever the book
    saves now; and it changes nothing the book saves."""
    ann, _ = studio.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    bid = studio.book(ann, text=TALE)
    studio.renders.go.set()
    e = studio.queued(ann, book=bid, options={"speed": 1.1})
    until(lambda: studio.entry(ann, e["id"])["state"] == "done")
    _, kb = journaled(studio.ui.queue.get(e["id"]).payload["work_dir"])
    now = {"engine": "openai", "voice": "alloy", "speed": 0.8}
    assert ann.put(f"/api/v2/books/{bid}/settings", json=now).status_code == 200
    studio.renders.go.clear()
    r = ann.post(f"/api/v2/jobs/{e['id']}/retake", json={"keys": [kb]})
    assert r.status_code == 202, r.text
    p = studio.ui.queue.get(r.json()["id"]).payload
    assert (p["engine"], p["options"]["speed"]) == ("cosyvoice3", 1.1) and p["voice"] != "alloy"
    got = ann.get(f"/api/v2/books/{bid}").json()
    assert {k: got[k] for k in now} == now
    studio.renders.go.set()
