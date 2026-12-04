"""A book's saved split and language (folivox.ui.book_settings): kept per book, applied wherever a book is loaded."""
from __future__ import annotations

import json

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from starlette.testclient import TestClient  # noqa: E402

from folivox.ui import book_settings  # noqa: E402
from folivox.ui.app import create_app  # noqa: E402
from folivox.ui.book_settings import BookSettings  # noqa: E402

TOKEN = "network-token-0123456789"
BASE = "http://192.0.2.20:8765"  # TEST-NET-1: a LAN address that is nobody's
OWNER = {"X-Folivox-Token": TOKEN}
BOOK = ("Tale.txt", ("A short tale.\n\nOnce there was a fox. " * 20).encode())


def make(tmp_path):
    app = create_app(token=TOKEN, port=8765, data_dir=tmp_path / "ui", network=True,
                     render=lambda b, o, e: o.output)
    return app, TestClient(app, base_url=BASE, follow_redirects=False)


def upload(c):
    r = c.post("/api/v2/books", files={"file": BOOK}, headers=OWNER)
    assert r.status_code == 200, r.text
    return r.json()


def test_nothing_saved_reads_as_the_books_own(tmp_path):
    assert book_settings.load(tmp_path, "abc") == BookSettings(2, None)


def test_voices_round_trip_and_default(tmp_path):
    """Several voices are saved per book; nothing saved, or anything but "one" or "cast", reads as one voice."""
    assert book_settings.load(tmp_path, "abc").voices == "one"
    book_settings.save(tmp_path, "abc", BookSettings(2, None, "cast"))
    assert book_settings.load(tmp_path, "abc") == BookSettings(2, None, "cast")
    for bad in ("two", 1, None):
        book_settings.settings_file(tmp_path, "abc").write_text(json.dumps({"voices": bad}))
        assert book_settings.load(tmp_path, "abc").voices == "one"


def test_everyone_else_round_trip_and_default(tmp_path):
    """Owner decision 7: Everyone else's voice is saved per book; nothing saved is the narrator's voice ("")."""
    assert book_settings.load(tmp_path, "abc").everyone_else == ""
    book_settings.save(tmp_path, "abc", BookSettings(everyone_else="en-kalynda"))
    assert book_settings.load(tmp_path, "abc").everyone_else == "en-kalynda"
    book_settings.settings_file(tmp_path, "abc").write_text(json.dumps({"everyone_else": 5}))
    assert book_settings.load(tmp_path, "abc").everyone_else == ""


def test_saved_settings_round_trip(tmp_path):
    book_settings.save(tmp_path, "abc", BookSettings(3, "de"))
    assert book_settings.load(tmp_path, "abc") == BookSettings(3, "de")


@pytest.mark.parametrize("raw", ["{", "[]", '{"depth": 0}', '{"depth": 7}', '{"depth": "2"}', '{"depth": true}'])
def test_a_bad_file_reads_as_the_books_own(tmp_path, raw):
    f = book_settings.settings_file(tmp_path, "abc")
    f.parent.mkdir(parents=True)
    f.write_text(raw, encoding="utf-8")
    assert book_settings.load(tmp_path, "abc").depth == 2


def test_a_language_that_is_not_text_reads_as_none(tmp_path):
    f = book_settings.settings_file(tmp_path, "abc")
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"depth": 3, "lang": 5}), encoding="utf-8")
    assert book_settings.load(tmp_path, "abc") == BookSettings(3, None)


def test_saved_language_survives_a_restart(tmp_path):
    app, owner = make(tmp_path)
    bid = upload(owner)["book_id"]
    book_settings.save(app.state.ui.data_dir, bid, BookSettings(2, "de"))
    again, _ = make(tmp_path)
    assert again.state.ui.book(bid)["book"].lang == "de"


def test_uploading_a_known_book_again_keeps_its_language(tmp_path):
    app, owner = make(tmp_path)
    bid = upload(owner)["book_id"]
    book_settings.save(app.state.ui.data_dir, bid, BookSettings(2, "de"))
    assert upload(owner)["lang"] == "de"


def test_remove_forgets_the_settings(tmp_path):
    app, owner = make(tmp_path)
    bid = upload(owner)["book_id"]
    book_settings.save(app.state.ui.data_dir, bid, BookSettings(3, "de"))
    assert owner.delete(f"/api/books/{bid}", headers=OWNER).status_code == 200
    assert upload(owner)["book_id"] == bid
    assert book_settings.load(app.state.ui.data_dir, bid) == BookSettings(2, None)


def test_checks_round_trip(tmp_path):
    """The owner's tries and strictness for a book (owner render controls); anything out of range reads as unset."""
    book_settings.save(tmp_path, "abc", BookSettings(takes=6, qa_level="high"))
    assert (book_settings.load(tmp_path, "abc").takes, book_settings.load(tmp_path, "abc").qa_level) == (6, "high")
    for raw in ({"takes": 11}, {"takes": 0}, {"takes": "6"}, {"takes": True}, {"qa_level": "max"}, {"qa_level": 1}):
        book_settings.settings_file(tmp_path, "bad").parent.mkdir(parents=True, exist_ok=True)
        book_settings.settings_file(tmp_path, "bad").write_text(json.dumps(raw), encoding="utf-8")
        got = book_settings.load(tmp_path, "bad")
        assert (got.takes, got.qa_level) == (None, None), raw


def test_stress_round_trip(tmp_path):
    """Russian reading aids saved with the book (the settings rule); anything but a stress mode reads as unset."""
    book_settings.save(tmp_path, "abc", BookSettings(stress="all"))
    assert book_settings.load(tmp_path, "abc").stress == "all"
    for raw in ({"stress": "marks"}, {"stress": 1}, {"stress": None}):
        book_settings.settings_file(tmp_path, "bad").parent.mkdir(parents=True, exist_ok=True)
        book_settings.settings_file(tmp_path, "bad").write_text(json.dumps(raw), encoding="utf-8")
        assert book_settings.load(tmp_path, "bad").stress is None, raw


def test_reader_voice_and_speed_round_trip(tmp_path):
    """The reader, voice and speed saved with the book (the settings rule, approved 2026-12-04); anything else reads as
    nothing saved."""
    book_settings.save(tmp_path, "abc", BookSettings(engine="cosyvoice3", voice="en-kalynda", speed=1.1))
    got = book_settings.load(tmp_path, "abc")
    assert (got.engine, got.voice, got.speed) == ("cosyvoice3", "en-kalynda", 1.1)
    for raw in ({"engine": ""}, {"engine": 3}, {"voice": ""}, {"voice": ["x"]}, {"speed": 1.15}, {"speed": "1.1"},
                {"speed": True}):
        book_settings.settings_file(tmp_path, "bad").parent.mkdir(parents=True, exist_ok=True)
        book_settings.settings_file(tmp_path, "bad").write_text(json.dumps(raw), encoding="utf-8")
        got = book_settings.load(tmp_path, "bad")
        assert (got.engine, got.voice, got.speed) == (None, None, None), raw
    assert book_settings.load(tmp_path, "none").speed is None  # nothing saved: the page's 1.0
