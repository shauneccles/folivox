"""The studio core seam: handlers reusable by person-scoped routes, and book ids that can be salted per person."""
from __future__ import annotations

import hashlib
from types import SimpleNamespace

from starlette.testclient import TestClient

from folivox.ui.app import create_app

TEXT = b"Chapter one.\n\nSome words to read aloud.\n"


def _app(tmp_path):
    return create_app(token="t", port=8765, data_dir=tmp_path / "ui", render=lambda b, o, e: o.output)


def test_store_book_without_salt_keeps_upstream_ids(tmp_path):
    core = _app(tmp_path).state.ui.core
    assert core.store_book(b"abc", "a.txt", "")["book_id"] == hashlib.sha256(b"abc").hexdigest()[:12]


def test_store_book_with_salt_gives_each_person_their_own_id(tmp_path):
    app = _app(tmp_path)
    state = app.state.ui
    ids = {s: state.core.store_book(TEXT, "a.txt", s)["book_id"] for s in ("owner", "g-00000001", "g-00000002")}
    assert len(set(ids.values())) == 3
    assert ids["owner"] == hashlib.sha256(b"owner\0" + TEXT).hexdigest()[:12]
    for bid in ids.values():
        assert state.book(bid)["path"].name == "a.txt"


def test_store_text_salts_over_title_and_text(tmp_path):
    core = _app(tmp_path).state.ui.core
    plain = core.store_text("T", "Hello there.", "")["book_id"]
    assert plain == hashlib.sha256(b"T\nHello there.").hexdigest()[:12]
    salted = core.store_text("T", "Hello there.", "g-1")["book_id"]
    assert salted == hashlib.sha256(b"g-1\0T\nHello there.").hexdigest()[:12]


def test_classic_upload_id_unchanged(tmp_path):
    c = TestClient(_app(tmp_path), base_url="http://127.0.0.1:8765", headers={"X-Folivox-Token": "t"})
    r = c.post("/api/books", files={"file": ("a.txt", TEXT)})
    assert r.status_code == 200
    assert r.json()["book_id"] == hashlib.sha256(TEXT).hexdigest()[:12]


def test_core_exposes_every_classic_handler(tmp_path):
    core = _app(tmp_path).state.ui.core
    assert set(core.handlers) >= {"get_meta", "put_meta", "get_pronounce", "put_pronounce", "get_cover", "book_audio",
                                  "book_chapters", "chapter_text", "job_events", "job_chapter", "voice_sample",
                                  "tts_estimate", "gen_estimate", "gen_start", "gen_take", "gen_add", "remove_book"}


def test_on_done_hooks_run_after_the_recorder(tmp_path):
    app = _app(tmp_path)
    state = app.state.ui
    seen = []
    state.core.on_done.append(seen.append)
    job = SimpleNamespace(kind="preview", result=None, events=[], id="j1")  # the recorder skips a preview
    state.manager._done(job)
    assert seen == [job]
