"""People's books on /api/v2: the same file is a book per person, and nobody sees another person's."""
from __future__ import annotations

import base64

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from starlette.testclient import TestClient  # noqa: E402

from folivox.ui.app import create_app  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.168.1.20:8765"
OWNER = {"X-Folivox-Token": TOKEN}
BOOK = ("Tale.txt", ("A short tale.\n\nOnce there was a fox. " * 20).encode())


def make(tmp_path):
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True,
                     render=lambda b, o, e: o.output)
    return app, TestClient(app, base_url=BASE, follow_redirects=False)


def guest_client(app, name):
    person, code = app.state.ui.people.invite(name)
    c = TestClient(app, base_url=BASE, follow_redirects=False)
    assert c.post(f"/join/{code}").status_code == 303
    return c, person


def upload(c, headers=None):
    r = c.post("/api/v2/books", files={"file": BOOK}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def ids(c, headers=None):
    return {b["book_id"] for b in c.get("/api/v2/books", headers=headers or {}).json()["books"]}


def test_a_guest_reads_why_a_book_cannot_be_read_in_plain_words(tmp_path):
    app, owner = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    broken = ("Tale.epub", b"this is not a zip file")
    r = ann.post("/api/v2/books", files={"file": broken})
    plain = "This book couldn't be read. Try another file or paste the text."
    assert r.status_code == 400 and r.json() == {"error": plain}
    r = owner.post("/api/v2/books", files={"file": broken}, headers=OWNER)
    assert r.status_code == 400 and r.json()["error"].startswith("Cannot read the book: ")  # the owner keeps the detail


def test_same_file_two_people_two_books(tmp_path):
    app, owner = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bob, _ = guest_client(app, "Bob")
    a, b, o = upload(ann), upload(bob), upload(owner, OWNER)
    assert len({a["book_id"], b["book_id"], o["book_id"]}) == 3
    assert a["person"] == {"id": ann_p.id, "name": "Ann"} and o["person"]["id"] == "owner"
    assert app.state.ui.owners.owner_of("book", a["book_id"]) == ann_p.id


def test_guest_lists_only_own_books(tmp_path):
    app, owner = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bob, _ = guest_client(app, "Bob")
    a, b = upload(ann), upload(bob)
    upload(owner, OWNER)
    assert ids(ann) == {a["book_id"]} and ids(bob) == {b["book_id"]}


def test_owner_lists_all_with_person(tmp_path):
    app, owner = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    a, o = upload(ann), upload(owner, OWNER)
    books = {b["book_id"]: b for b in owner.get("/api/v2/books", headers=OWNER).json()["books"]}
    assert set(books) == {a["book_id"], o["book_id"]}
    assert books[a["book_id"]]["person"] == {"id": ann_p.id, "name": "Ann"}
    assert books[o["book_id"]]["person"] == {"id": "owner", "name": "Owner"}
    assert books[a["book_id"]]["title"]


def test_preexisting_books_are_owners(tmp_path):
    app, owner = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    classic = owner.post("/api/books", files={"file": BOOK}, headers=OWNER).json()["book_id"]
    assert classic in ids(owner, OWNER)
    assert classic not in ids(ann)
    assert upload(ann)["book_id"] != classic  # the guest's copy of the same file is their own


def test_pasted_text_belongs_to_the_guest(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    r = ann.post("/api/v2/books/text", json={"title": "Note", "text": "Hello there. " * 10})
    assert r.status_code == 200 and r.json()["person"]["id"] == ann_p.id
    assert ids(ann) == {r.json()["book_id"]}
    assert ann.post("/api/v2/books/text", json={"text": " "}).status_code == 400


ROUTES = [("GET", ""), ("DELETE", ""), ("GET", "/meta"), ("PUT", "/meta"), ("GET", "/pronounce"),
          ("PUT", "/pronounce"), ("GET", "/cover"), ("GET", "/audio"), ("GET", "/chapters"), ("GET", "/words"),
          ("PUT", "/words/Zarathustra"), ("GET", "/words/takes/0123456789abcdef"), ("GET", "/tags"),
          ("POST", "/tags/suggest"), ("POST", "/tags/add"), ("POST", "/tags/accept"), ("POST", "/tags/dismiss"),
          ("POST", "/tags/remove"), ("GET", "/tags/lines"), ("GET", "/tags/model"), ("POST", "/tags/model"),
          ("GET", "/tags/model/state"), ("POST", "/tags/model/cancel"), ("GET", "/words/Zarathustra/uses"),
          ("GET", "/words/Zarathustra/choices"), ("POST", "/words/Zarathustra/more"),
          ("POST", "/words/Zarathustra/chips"), ("POST", "/words/Zarathustra/build"), ("GET", "/readers"),
          ("PUT", "/settings"), ("PUT", "/cover")]
BY_EAR = ("/choices", "/more", "/chips", "/build")  # need espeak-ng: tests/test_ui_inbook.py runs them with its output
NOTHING_YET = ("/audio", "/tags/accept", "/tags/dismiss", "/tags/remove")  # a 404 of their own until made
MODEL = "/tags/model"  # the book's own model: tests/test_ui_tags.py runs it with a fake, never the real one


@pytest.mark.parametrize("method,suffix", ROUTES)
def test_route_matrix_hides_other_peoples_books(tmp_path, method, suffix):
    app, owner = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bob, _ = guest_client(app, "Bob")
    theirs, owners = upload(bob)["book_id"], upload(owner, OWNER)["book_id"]
    body = {"text": ""} if suffix == "/pronounce" else {"say": "", "scope": "yours"} if "/words" in suffix else \
        {"chapter": 0, "b": 0, "at": 0, "tag": "whisper"} if "/tags/" in suffix else \
        {"depth": 1} if suffix == "/settings" else {"mode": "none"} if suffix == "/cover" else {}
    send = {"json": body} if method in ("PUT", "POST") else {}
    for bid in (theirs, owners):
        r = ann.request(method, f"/api/v2/books/{bid}{suffix}", **send)
        assert r.status_code == 404 and r.json() == {"error": "Not found"}, (bid, r.text)
    if suffix not in NOTHING_YET and (method, suffix) != ("GET", "/cover") and "/takes/" not in suffix \
            and not suffix.startswith(MODEL) and not suffix.endswith(BY_EAR):  # a 404 of their own
        own = upload(ann)["book_id"]
        r = ann.request(method, f"/api/v2/books/{own}{suffix}", **send)
        assert r.status_code == 200, r.text


def test_owner_reads_a_guests_book(tmp_path):
    app, owner = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    assert owner.get(f"/api/v2/books/{bid}/chapters", headers=OWNER).status_code == 200
    assert owner.get(f"/api/v2/books/{bid}", headers=OWNER).json()["person"]["name"] == "Ann"


def test_delete_drops_ownership(tmp_path):
    app, _ = make(tmp_path)
    ann, ann_p = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    assert ann.delete(f"/api/v2/books/{bid}").status_code == 200
    assert ids(ann) == set() and app.state.ui.owners.ids_of("book", ann_p.id) == set()
    assert ann.get(f"/api/v2/books/{bid}").status_code == 404


def test_settings_save_the_split_and_the_language(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1})
    assert r.status_code == 200, r.text
    book = app.state.ui.book(bid)["book"]
    assert r.json()["depth"] == 1 and len(r.json()["chapters"]) == len(book.chapters(1))
    assert ann.get(f"/api/v2/books/{bid}/chapters").json()["depth"] == 1
    assert ann.get(f"/api/v2/books/{bid}").json()["depth"] == 1
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"lang": "de"}).json()["lang"] == "de"
    assert {b["book_id"]: b for b in ann.get("/api/v2/books").json()["books"]}[bid]["lang"] == "de"
    assert book.lang == "de"


@pytest.mark.parametrize("body,words", [
    ({"depth": 0}, "depth must be a whole number from 1 to 6"),
    ({"depth": 7}, "depth must be a whole number from 1 to 6"),
    ({"depth": "2"}, "depth must be a whole number from 1 to 6"),
    ({"depth": True}, "depth must be a whole number from 1 to 6"),
    ({"lang": "xx"}, "Unknown language"),
    ({"lang": 5}, "Unknown language"),
    ([], "The request body must be a JSON object"),
])
def test_settings_refuse_bad_values(tmp_path, body, words):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/settings", json=body)
    assert r.status_code == 400 and r.json() == {"error": words}


def test_the_summary_shows_edited_details(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    assert ann.put(f"/api/v2/books/{bid}/meta", json={"title": "Better"}).status_code == 200
    listed = {b["book_id"]: b for b in ann.get("/api/v2/books").json()["books"]}[bid]
    assert listed["title"] == "Better"
    assert ann.get(f"/api/v2/books/{bid}").json()["title"] == "Better"
    assert ann.get(f"/api/v2/books/{bid}/chapters").json()["title"] == "Better"
    ann.put(f"/api/v2/books/{bid}/meta", json={"reset": True})
    assert ann.get(f"/api/v2/books/{bid}").json()["title"] == "Tale"


def test_a_single_book_says_its_cover(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    got = ann.get(f"/api/v2/books/{bid}").json()
    assert got["cover"] == "" and got["has_cover"] is False


PARTS = ("Parts.txt", b"""PART ONE

CHAPTER 1

Once there was a fox who lived by the river and watched the boats.

CHAPTER 2

The fox went to the town and saw the market and its people.

PART TWO

CHAPTER 3

At the end the fox came home again and slept.
""")


def marked_book(app, client):
    """A guest's book in three chapters at depth 2 (two at depth 1), with markup made at depth 2 on chapters 0 and 2."""
    from folivox import markup as mk

    r = client.post("/api/v2/books", files={"file": PARTS})
    assert r.status_code == 200, r.text
    bid = r.json()["book_id"]
    book = app.state.ui.book(bid)["book"]
    m = mk.Markup(depth=2)
    m.ensure_speaker(1, "Fox")
    m.assign(0, 0, 0, 4, 1)
    m.add_mark(2, 0, 3, "sighs")
    mk.stamp(m, book.chapters(2))
    path = app.state.ui.data_dir / "markup" / f"{bid}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    m.save(path)
    return bid, path


def test_a_split_change_moves_the_markup_depth(tmp_path):
    from folivox import markup as mk

    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid, path = marked_book(app, ann)
    before = sorted(mk.Markup.load(path).chapters)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).status_code == 200
    after = mk.Markup.load(path)
    assert after.depth == 1 and after.chapters == {} and len(after.kept) == len(before)  # kept by their text
    back = ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 2}).json()
    again = mk.Markup.load(path)
    assert back["marked_stale"]["2"] == 0 and again.depth == 2 and sorted(again.chapters) == before
    assert again.kept == {}


def test_chapters_name_the_marked_chapters_a_split_leaves_stale(tmp_path):
    """Spec decision 3: the split change's warning names the stale chapters (Characters phase 4, Task 20)."""
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid, _ = marked_book(app, ann)
    titles = [c.title for c in app.state.ui.book(bid)["book"].chapters(2)]
    got = ann.get(f"/api/v2/books/{bid}/chapters").json()["marked_stale_names"]
    assert got == {"1": [titles[0], titles[2]], "2": [], "3": []}


def test_mark_them_again_names_the_chapters_at_the_new_split_holding_the_old_marks(tmp_path):
    """Task 20: after a split change, the chapters to mark again are those of the new split whose text was marked: the
    old chapter 3 is in the new chapter 2, though no chapter 3 is left."""
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid, _ = marked_book(app, ann)
    assert ann.get(f"/api/v2/books/{bid}/cast").json()["stale_chapters"] == []
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).status_code == 200
    assert ann.get(f"/api/v2/books/{bid}/cast").json()["stale_chapters"] == [1, 2]
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 2}).status_code == 200
    assert ann.get(f"/api/v2/books/{bid}/cast").json()["stale_chapters"] == []  # the old split finds its marks


def test_a_run_at_the_new_split_loses_no_marks_of_the_old_one(tmp_path):
    """Review H1, through the routes: the new chapter 1 marked at "Fewer, longer" (as a run leaves it), then back to
    "Usual": both marked chapters come back as they were, and nothing is offered to mark again."""
    from folivox import markup as mk
    from folivox.ui import tags_routes

    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid, path = marked_book(app, ann)
    before = {i: cm.spans + [] for i, cm in mk.Markup.load(path).chapters.items()}
    book = app.state.ui.book(bid)["book"]
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).status_code == 200
    ones = book.chapters(1)

    def run(m):
        cm = m.chapter(0, ones[0].title, mk.chapter_sig(ones[0]))
        m.assign(0, 0, 0, 4, 1)
        cm.done = True
        mk.stamp(m, ones)

    tags_routes.change_markup(app.state.ui, bid, run)
    assert ann.get(f"/api/v2/books/{bid}/cast").json()["stale_chapters"] == [2]  # Part Two's text, still offered
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 2}).status_code == 200
    m = mk.Markup.load(path)
    assert {i: cm.spans for i, cm in m.chapters.items()} == before
    assert ann.get(f"/api/v2/books/{bid}/cast").json()["stale_chapters"] == []


def test_a_save_from_the_classic_page_keeps_the_marks_of_other_splits(tmp_path):
    """Review H1: the classic editor sends back only what it shows; the marks kept for another split stay."""
    from folivox import markup as mk

    app, owner = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid, path = marked_book(app, ann)
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).status_code == 200
    body = owner.get(f"/api/books/{bid}/markup", headers=OWNER).json()
    body.pop("kept", None)
    r = owner.put(f"/api/books/{bid}/markup", json=body, headers=OWNER)
    assert r.status_code == 200, r.text
    assert len(mk.Markup.load(path).kept) == 2


def test_chapters_say_how_many_marked_chapters_go_stale(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid, _ = marked_book(app, ann)
    assert ann.get(f"/api/v2/books/{bid}/chapters").json()["marked_stale"] == {"1": 2, "2": 0, "3": 0}
    plain = upload(ann)["book_id"]
    assert ann.get(f"/api/v2/books/{plain}/chapters").json()["marked_stale"] == {}


def test_the_split_waits_for_a_running_markup_task(tmp_path):
    from folivox.ui.markup_routes import Task

    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid, _ = marked_book(app, ann)
    task = Task()
    task.state = "running"
    app.state.ui.markup_tasks[bid] = task
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1})
    assert r.status_code == 409
    assert r.json() == {"error": "This book's cast and tags are being made. Try again when they're done."}
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"lang": "de"}).status_code == 200


GERMAN = ("Fuchs.txt", ("Der Fuchs lebte am Fluss und sah jeden Morgen den Booten zu, die langsam vorbeizogen. "
                        "Im Winter war das Wasser kalt, und die Kinder liefen über das Eis zur Schule. ").encode() * 12)
GREEK = ("Alepou.txt", ("Η αλεπού ζούσε δίπλα στο ποτάμι και κοίταζε κάθε πρωί τις βάρκες που περνούσαν αργά. "
                        "Τον χειμώνα το νερό ήταν κρύο και τα παιδιά περπατούσαν στον πάγο ως το σχολείο. "
                        ).encode() * 12)


def test_chapters_name_the_language_the_text_reads_as(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    r = ann.post("/api/v2/books", files={"file": GREEK})
    assert r.status_code == 200, r.text
    bid = r.json()["book_id"]
    app.state.ui.book(bid)["book"].lang = "en"  # as a file's wrong language property leaves it
    assert ann.get(f"/api/v2/books/{bid}/chapters").json()["detected"] == "el"
    # a language the person chose is theirs: never second-guessed, even when it's the one the text doesn't read as
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"lang": "en"}).json()["detected"] is None
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"lang": "el"}).json()["detected"] is None


def test_a_language_the_detector_could_be_mistaking_is_not_named(tmp_path):
    """Review N2: German text could be Swedish or Danish to the detector, so the Book step lists no language first."""
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = ann.post("/api/v2/books", files={"file": GERMAN}).json()["book_id"]
    app.state.ui.book(bid)["book"].lang = "en"
    assert ann.get(f"/api/v2/books/{bid}/chapters").json()["detected"] is None


def test_settings_save_several_voices(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    got = ann.put(f"/api/v2/books/{bid}/settings", json={"voices": "cast"}).json()
    assert (got["voices"], got["depth"]) == ("cast", 2)
    assert ann.get(f"/api/v2/books/{bid}").json()["voices"] == "cast"
    assert {b["book_id"]: b for b in ann.get("/api/v2/books").json()["books"]}[bid]["voices"] == "cast"
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).json()["voices"] == "cast"  # kept


def test_settings_keep_everyone_else(tmp_path):
    """A split, language or voices change keeps the rest of the book's settings, Everyone else's voice with them."""
    from folivox.ui import book_settings

    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    data_dir = tmp_path / "ui"
    book_settings.save(data_dir, bid, book_settings.BookSettings(everyone_else="en-kalynda"))
    for body in ({"depth": 1}, {"voices": "cast"}, {"lang": "de"}):
        assert ann.put(f"/api/v2/books/{bid}/settings", json=body).status_code == 200
        assert book_settings.load(data_dir, bid).everyone_else == "en-kalynda", body


@pytest.mark.parametrize("bad", ["two", True, None])
def test_settings_refuse_bad_voices(tmp_path, bad):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"voices": bad})
    assert r.status_code == 400 and r.json() == {"error": "voices must be one or cast"}


def test_a_split_change_carries_the_chosen_chapters_and_says_when_they_grow(tmp_path):
    """Review N1: the chapters chosen at the old split come back at the new one, with whether they now hold more text
    than was chosen (the Make step says so before anything is made)."""
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = ann.post("/api/v2/books", files={"file": PARTS}).json()["book_id"]
    got = ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1, "chosen": [2]}).json()
    assert (got["chosen"], got["grew"]) == ([1], True)
    got = ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 2, "chosen": [1]}).json()
    assert (got["chosen"], got["grew"]) == ([1, 2], False)
    assert "chosen" not in ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).json()
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"chosen": ["x"]}).status_code == 400


def test_language_use_keeps_several_books(tmp_path, monkeypatch):
    from folivox.lang import detect

    app, owner = make(tmp_path)
    a = upload(owner, OWNER)["book_id"]
    b = owner.post("/api/v2/books", files={"file": PARTS}, headers=OWNER).json()["book_id"]
    calls = []
    real = detect.shares
    monkeypatch.setattr(detect, "shares", lambda text: calls.append(1) or real(text))
    for bid in (a, b, a, b):
        app.state.ui.core.language_use(bid, 2)
    assert len(calls) == 2


def narrator_tag(tmp_path, app, bid) -> str:
    """The Narrator tag (composer) of an m4b written with the details a render of this book would use."""
    import json
    import subprocess

    import numpy as np
    import soundfile as sf

    from folivox import pipeline
    from folivox.audio.assemble import ChapterAudio, write_m4b

    ui = app.state.ui
    opts = ui.core.build_options({"book_id": bid, "voice": "en-kalynda", "options": {}}, ui.book(bid), "render")
    wav = tmp_path / "c.flac"
    sf.write(str(wav), (0.1 * np.sin(np.arange(24000) / 20)).astype("float32"), 24000)
    out = tmp_path / "b.m4b"
    write_m4b([ChapterAudio("One", wav, 1.0)], out, pipeline.book_meta(ui.book(bid)["book"], opts))
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-of", "json", str(out)], capture_output=True,
                           text=True, check=True)
    return {k.lower(): v for k, v in json.loads(probe.stdout)["format"]["tags"].items()}.get("composer", "")


def test_a_blank_narrator_is_the_voices_name_in_the_m4b(tmp_path):
    app, owner = make(tmp_path)
    bid = upload(owner, OWNER)["book_id"]
    assert narrator_tag(tmp_path, app, bid) == "Kalynda"


def test_an_entered_narrator_wins(tmp_path):
    app, owner = make(tmp_path)
    bid = upload(owner, OWNER)["book_id"]
    assert owner.put(f"/api/v2/books/{bid}/meta", json={"narrator": "Anna"}, headers=OWNER).status_code == 200
    assert narrator_tag(tmp_path, app, bid) == "Anna"


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
                       "hKmMIQAAAABJRU5ErkJggg==")  # 1x1


def test_a_guest_sets_their_own_books_cover(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/cover", files={"file": ("c.png", PNG, "image/png")})
    assert r.status_code == 200 and r.json() == {"cover": "custom"}, r.text
    got = ann.get(f"/api/v2/books/{bid}/cover")  # read on upload and kept as a JPEG, as the render will use it
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert jpeg_size(got.content) == (1, 1)
    ui = app.state.ui
    opts = ui.core.build_options({"book_id": bid, "voice": "en-kalynda", "options": {}}, ui.book(bid), "render")
    assert opts.cover is not None and opts.cover.read_bytes() == got.content
    assert ann.put(f"/api/v2/books/{bid}/cover", json={"mode": "none"}).json() == {"cover": "none"}
    assert ann.get(f"/api/v2/books/{bid}/cover").status_code == 404
    assert ann.put(f"/api/v2/books/{bid}/cover", json={"mode": "book"}).json() == {"cover": ""}


def test_a_cover_must_be_an_image(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/cover", files={"file": ("c.png", b"not an image", "image/png")})
    assert r.status_code == 415 and r.json() == {"error": "Use a JPEG, PNG, WebP or GIF image"}


def png(width: int, height: int, rows: int | None = None) -> bytes:
    """A grey RGB PNG of this size; `rows`: only that many rows of pixel data (a file that ends early)."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    raw = (b"\x00" + b"\x80" * (width * 3)) * (height if rows is None else rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def jpeg_size(data: bytes) -> tuple[int, int]:
    """(width, height) from a JPEG's frame header."""
    assert data[:3] == b"\xff\xd8\xff", data[:8]
    i = 2
    while i < len(data):
        marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        i += 2 + length
    raise AssertionError("no frame header")


def test_a_cover_that_only_starts_like_a_jpeg_is_refused(tmp_path):
    """Review M1: the first bytes of a JPEG and then none, refused on upload, not at the end of a render."""
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    fake = b"\xff\xd8\xff\xe0" + b"not really a picture, " * 40
    r = ann.put(f"/api/v2/books/{bid}/cover", files={"file": ("c.jpg", fake, "image/jpeg")})
    assert r.status_code == 415 and r.json() == {"error": "Use a JPEG, PNG, WebP or GIF image"}
    assert ann.get(f"/api/v2/books/{bid}/cover").status_code == 404  # nothing kept


def test_a_cover_of_too_many_pixels_is_refused_before_it_is_read(tmp_path):
    """Review M1: 20000 x 20000 is 1.2 GB once decoded; its header says so, and that's as far as it's read."""
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/cover", files={"file": ("c.png", png(20_000, 20_000, rows=4), "image/png")})
    assert r.status_code == 413 and r.json() == {"error": "The image is too large: at most 40 megapixels"}


def test_a_big_cover_is_kept_at_1600_px(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    assert ann.put(f"/api/v2/books/{bid}/cover", files={"file": ("c.png", png(2400, 1200), "image/png")}).status_code \
        == 200
    assert jpeg_size(ann.get(f"/api/v2/books/{bid}/cover").content) == (1600, 800)


def test_a_cover_body_must_be_an_object(tmp_path):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/cover", json=[])
    assert r.status_code == 400 and r.json() == {"error": "mode must be book or none"}


# ---- owner render controls: tries and strictness saved with the book ---------------------------------------------
def test_owner_saves_checks_for_a_book(tmp_path):
    app, owner = make(tmp_path)
    bid = upload(owner, OWNER)["book_id"]
    r = owner.put(f"/api/v2/books/{bid}/settings", json={"takes": 6, "qa_level": "high"}, headers=OWNER)
    assert r.status_code == 200, r.text
    assert (r.json()["takes"], r.json()["qa_level"]) == (6, "high")
    got = owner.get(f"/api/v2/books/{bid}", headers=OWNER).json()
    assert (got["takes"], got["qa_level"]) == (6, "high")
    chapters = owner.get(f"/api/v2/books/{bid}/chapters", headers=OWNER).json()
    assert (chapters["takes"], chapters["qa_level"]) == (6, "high")
    r = owner.put(f"/api/v2/books/{bid}/settings", json={"takes": None}, headers=OWNER)
    assert (r.json()["takes"], r.json()["qa_level"]) == (None, "high")


@pytest.mark.parametrize("body,words", [
    ({"takes": 0}, "takes must be a whole number from 1 to 10"),
    ({"takes": "6"}, "takes must be a whole number from 1 to 10"),
    ({"qa_level": "max"}, "qa_level must be low, standard or high"),
])
def test_owner_checks_refuse_bad_values(tmp_path, body, words):
    app, owner = make(tmp_path)
    bid = upload(owner, OWNER)["book_id"]
    r = owner.put(f"/api/v2/books/{bid}/settings", json=body, headers=OWNER)
    assert r.status_code == 400 and r.json() == {"error": words}


def test_a_guest_cannot_save_checks(tmp_path):
    app, owner = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    for body in ({"takes": 6}, {"qa_level": "high"}):
        r = ann.put(f"/api/v2/books/{bid}/settings", json=body)
        assert r.status_code == 403 and r.json() == {"error": "Only the studio's owner can do this."}
    for answer in (ann.get(f"/api/v2/books/{bid}").json(), ann.get(f"/api/v2/books/{bid}/chapters").json(),
                   ann.put(f"/api/v2/books/{bid}/settings", json={"depth": 1}).json()):
        assert "takes" not in answer and "qa_level" not in answer
    # the owner reads them on a guest's book
    assert owner.get(f"/api/v2/books/{bid}", headers=OWNER).json()["takes"] is None


# ---- Russian reading aids: with the book, for anyone on their own book (the settings rule) -----------------------
def test_a_guest_saves_reading_aids_on_their_own_book(tmp_path):
    app, owner = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"stress": "all"})
    assert r.status_code == 200, r.text
    assert r.json()["stress"] == "all"
    assert ann.get(f"/api/v2/books/{bid}").json()["stress"] == "all"
    assert {b["book_id"]: b for b in ann.get("/api/v2/books").json()["books"]}[bid]["stress"] == "all"
    assert ann.put(f"/api/v2/books/{bid}/settings", json={"stress": None}).json()["stress"] is None
    bob, _ = guest_client(app, "Bob")
    assert bob.put(f"/api/v2/books/{bid}/settings", json={"stress": "all"}).status_code == 404


@pytest.mark.parametrize("bad", ["marks", 1, True])
def test_reading_aids_refuse_bad_values(tmp_path, bad):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"stress": bad})
    assert r.status_code == 400 and r.json() == {"error": "stress must be one of none, yo, all"}


# ---- the reader, voice and speed saved with the book (the settings rule, approved 2026-12-04) ---------------------
def test_a_guest_saves_reader_voice_and_speed_on_their_own_book(tmp_path):
    app, _ = make(tmp_path)
    ann, person = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    before = ann.get(f"/api/v2/books/{bid}").json()
    assert (before["engine"], before["voice"], before["speed"]) == (None, None, None)  # nothing saved: today's ways
    engine = person.engines[0]
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"engine": engine, "voice": "en-kalynda", "speed": 1.1})
    assert r.status_code == 200, r.text
    assert (r.json()["engine"], r.json()["voice"], r.json()["speed"]) == (engine, "en-kalynda", 1.1)
    got = ann.get(f"/api/v2/books/{bid}").json()
    assert (got["engine"], got["voice"], got["speed"]) == (engine, "en-kalynda", 1.1)
    listed = {b["book_id"]: b for b in ann.get("/api/v2/books").json()["books"]}[bid]
    assert (listed["engine"], listed["voice"], listed["speed"]) == (engine, "en-kalynda", 1.1)
    # one at a time: the others stay; null clears
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"speed": None})
    assert (r.json()["engine"], r.json()["voice"], r.json()["speed"]) == (engine, "en-kalynda", None)
    bob, _ = guest_client(app, "Bob")
    assert bob.put(f"/api/v2/books/{bid}/settings", json={"speed": 0.9}).status_code == 404


def test_a_guest_cannot_save_a_reader_they_dont_have(tmp_path):
    from folivox.tts import ENGINES

    app, _ = make(tmp_path)
    ann, person = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    other = next(n for n in ENGINES.names() if n not in person.engines)
    r = ann.put(f"/api/v2/books/{bid}/settings", json={"engine": other})
    assert r.status_code == 400 and r.json() == {"error": "engine must be one of your readers"}


def test_the_owner_saves_any_known_reader(tmp_path):
    app, owner = make(tmp_path)
    bid = upload(owner, OWNER)["book_id"]
    r = owner.put(f"/api/v2/books/{bid}/settings", json={"engine": "openai"}, headers=OWNER)
    assert r.json()["engine"] == "openai"
    r = owner.put(f"/api/v2/books/{bid}/settings", json={"engine": "no-such-reader"}, headers=OWNER)
    assert r.status_code == 400 and r.json() == {"error": "engine must be one of your readers"}


@pytest.mark.parametrize("body,words", [
    ({"speed": 1.15}, "speed must be one of 0.8, 0.9, 1, 1.1, 1.2"),
    ({"speed": "1.1"}, "speed must be one of 0.8, 0.9, 1, 1.1, 1.2"),
    ({"speed": True}, "speed must be one of 0.8, 0.9, 1, 1.1, 1.2"),
    ({"voice": ""}, "voice must be a voice's id"),
    ({"voice": 3}, "voice must be a voice's id"),
])
def test_book_reader_settings_refuse_bad_values(tmp_path, body, words):
    app, _ = make(tmp_path)
    ann, _ = guest_client(app, "Ann")
    bid = upload(ann)["book_id"]
    r = ann.put(f"/api/v2/books/{bid}/settings", json=body)
    assert r.status_code == 400 and r.json() == {"error": words}
