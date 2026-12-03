"""The book's reader for a person and a voice (GET /api/v2/books/{id}/readers): the studio's pick by the owner's order,
the readers to compare by ear and the line they read (reader choice, owner decision 2026-12-03)."""
from __future__ import annotations

from dataclasses import replace

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from test_ui_v2_jobs import EN_VOICE, OWNER, studio  # noqa: E402, F401 — the jobs studio

from folivox.tts import builds, fish_check  # noqa: E402
from folivox.ui import preflight  # noqa: E402

SAID = "\u201cWhere are you going?\u201d asked the fox. \u201cTo the river, to see the boats come in.\u201d\n\n"
DIALOGUE = "Chapter 1\n\n" + SAID * 20 + "They walked on.\n"


@pytest.fixture
def ready(studio, monkeypatch):  # noqa: F811
    """Every local reader is set up here, and the Fish readers take the built-in voices."""
    real = preflight.studio_env
    monkeypatch.setattr(preflight, "studio_env", lambda state: replace(
        real(state), installed=lambda engine: True, licence_accepted=lambda engine: True))
    monkeypatch.setattr(fish_check, "bundled_voices_allowed", lambda: True)
    return studio


def readers(c, book, voice=EN_VOICE, headers=None):
    r = c.get(f"/api/v2/books/{book}/readers", params={"voice": voice}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_guest_gets_the_first_reader_of_the_order_their_voice_works_with(ready):
    ann, _ = ready.guest(engines=["cosyvoice3", "voxcpm2"])
    got = readers(ann, ready.book(ann))
    assert got["pick"] == {"engine": "voxcpm2", "why": "order"}
    assert got["readers"] == [{"engine": "voxcpm2", "terms": "none"}, {"engine": "cosyvoice3", "terms": "none"}]
    assert got["line"].startswith("Once there was a fox in a quiet village.") and 80 <= len(got["line"]) <= 220
    # no voice, or one the person can't use: nothing to pick
    assert readers(ann, ready.book(ann), voice="")["pick"] is None


def test_the_owners_order_changes_the_pick(ready):
    ann, _ = ready.guest(engines=["cosyvoice3", "voxcpm2"])
    assert ready.owner.put("/api/v2/readers/order", json={"order": ["cosyvoice3"]}, headers=OWNER).status_code == 200
    got = readers(ann, ready.book(ann))
    assert got["pick"] == {"engine": "cosyvoice3", "why": "order"}
    assert [r["engine"] for r in got["readers"]] == ["cosyvoice3", "voxcpm2"]


def test_a_dialogue_book_gets_drama3_once_its_terms_are_accepted(ready):
    ann, _ = ready.guest(engines=["cosyvoice3", "voxcpm2", "fish-drama3"])
    book = ready.book(ann, text=DIALOGUE)
    got = readers(ann, book)
    assert got["pick"] == {"engine": "voxcpm2", "why": "order"}
    assert got["readers"][-1] == {"engine": "fish-drama3", "terms": "due"}
    lic = builds.guest_terms("fish-drama3")
    assert ann.post(f"/api/v2/terms/{lic.id}", json={"sha256": lic.text_sha256}).status_code == 200
    got = readers(ann, book)
    assert got["pick"] == {"engine": "fish-drama3", "why": "dialogue"}
    assert {"engine": "fish-drama3", "terms": "accepted"} in got["readers"]
    # a book with little dialogue keeps the order's reader
    assert readers(ann, ready.book(ann))["pick"] == {"engine": "voxcpm2", "why": "order"}


def test_a_reader_not_allowed_or_not_ready_is_not_offered(ready, monkeypatch):
    ann, _ = ready.guest(engines=["cosyvoice3", "voxcpm2", "openai"])
    env = preflight.studio_env
    monkeypatch.setattr(preflight, "studio_env", lambda state: replace(
        env(state), installed=lambda engine: engine != "voxcpm2"))
    got = readers(ann, ready.book(ann))
    assert got["pick"] == {"engine": "cosyvoice3", "why": "order"}
    # VoxCPM2 is not set up, Fish S2 is not this guest's, an online reader can't read a catalog voice
    assert [r["engine"] for r in got["readers"]] == ["cosyvoice3"]


def test_another_persons_book_is_not_found(ready):
    ann, _ = ready.guest()
    bob, _ = ready.guest("Bob")
    assert bob.get(f"/api/v2/books/{ready.book(ann)}/readers", params={"voice": EN_VOICE}).status_code == 404
