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
    assert got["readers"] == [{"engine": "voxcpm2", "terms": "none", "paid": False},
                              {"engine": "cosyvoice3", "terms": "none", "paid": False}]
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
    assert got["readers"][-1] == {"engine": "fish-drama3", "terms": "due", "paid": False}
    lic = builds.guest_terms("fish-drama3")
    assert ann.post(f"/api/v2/terms/{lic.id}", json={"sha256": lic.text_sha256}).status_code == 200
    got = readers(ann, book)
    assert got["pick"] == {"engine": "fish-drama3", "why": "dialogue"}
    assert {"engine": "fish-drama3", "terms": "accepted", "paid": False} in got["readers"]
    # a book with little dialogue keeps the order's reader
    assert readers(ann, ready.book(ann))["pick"] == {"engine": "voxcpm2", "why": "order"}


def test_a_reader_not_allowed_or_not_ready_is_not_offered(ready, monkeypatch):
    ann, _ = ready.guest(engines=["cosyvoice3", "voxcpm2", "openai"])
    env = preflight.studio_env
    monkeypatch.setattr(preflight, "studio_env", lambda state: replace(
        env(state), installed=lambda engine: engine != "voxcpm2"))
    got = readers(ann, ready.book(ann))
    assert got["pick"] == {"engine": "cosyvoice3", "why": "order"}
    # VoxCPM2 is not set up, Fish S2 is not this guest's, the online reader has no key here
    assert [r["engine"] for r in got["readers"]] == ["cosyvoice3"]


@pytest.fixture
def online(ready, monkeypatch):
    """The online reader is set up (a key, a known price): a dry one, nothing is ever sent to the provider here."""
    real = preflight.studio_env
    monkeypatch.setattr(preflight, "studio_env", lambda state: replace(
        real(state), key_present=lambda engine: True, price_known=lambda engine: True))
    return ready


def test_an_online_reader_is_compared_with_its_cost_and_never_picked(online):
    """Owner decision 2026-12-03: a guest's online readers go into the comparison, marked paid; the studio never picks
    one, even first in the owner's order."""
    ann, _ = online.guest(engines=["openai", "cosyvoice3"], allowance_usd=5.0)
    got = readers(ann, online.book(ann))
    assert got["pick"] == {"engine": "cosyvoice3", "why": "order"}
    # the owner's order is of the local readers; the online ones come after them
    assert got["readers"] == [{"engine": "cosyvoice3", "terms": "none", "paid": False},
                              {"engine": "openai", "terms": "none", "paid": True}]
    # with only the online reader, nothing is picked: the guest chooses it, at its cost
    solo, _ = online.guest("Solo", engines=["openai"], allowance_usd=5.0)
    got = readers(solo, online.book(solo))
    assert got["pick"] is None and [r["engine"] for r in got["readers"]] == ["openai"]


def test_an_online_reader_is_filtered_by_language_and_allowance(online, monkeypatch):
    ann, _ = online.guest(engines=["cosyvoice3", "openai"], allowance_usd=5.0)
    assert [r["engine"] for r in readers(ann, online.book(ann))["readers"]] == ["cosyvoice3", "openai"]
    env = preflight.studio_env
    monkeypatch.setattr(preflight, "studio_env", lambda state: replace(
        env(state), speaks=lambda engine, lang: engine != "openai"))
    assert [r["engine"] for r in readers(ann, online.book(ann))["readers"]] == ["cosyvoice3"]
    monkeypatch.setattr(preflight, "studio_env", env)
    spent, _ = online.guest("Spent", engines=["cosyvoice3", "openai"], allowance_usd=0.0)
    assert [r["engine"] for r in readers(spent, online.book(spent))["readers"]] == ["cosyvoice3"]


def test_another_persons_book_is_not_found(ready):
    ann, _ = ready.guest()
    bob, _ = ready.guest("Bob")
    assert bob.get(f"/api/v2/books/{ready.book(ann)}/readers", params={"voice": EN_VOICE}).status_code == 404


def test_a_sample_too_long_for_voxcpm2_is_said_before_the_click_and_the_pick_skips_it(ready, tmp_path, monkeypatch):
    """2026-12-04: a 16 s sample on VoxCPM2 was a 500 mid-render. On a server without room for it, the preflight says
    so in plain words and the reader pick takes another reader; a sample that fits is VoxCPM2's as before."""
    import numpy as np
    import soundfile as sf

    from folivox import voices as catalog
    from folivox.tts import native_setup

    monkeypatch.setattr(native_setup, "server_path", lambda *a, **k: None)  # an older server: audio.cpp's 15 s
    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    ids = {}
    for secs in (16.0, 10.0):
        wav = tmp_path / f"v{secs:.0f}.wav"
        sf.write(str(wav), (0.3 * np.sin(np.arange(int(24000 * secs)) / 9)).astype("float32"), 24000)
        v = catalog.add(f"mine-{secs:.0f}", wav, "Once there was a fox.", name=f"Mine {secs:.0f}", gender="f", lang="en")
        ready.ui.owners.set("voice", v.id, "owner", origin="recorded")
        ids[secs] = v.id
    book = ready.book(ready.owner, OWNER)
    got = readers(ready.owner, book, voice=ids[16.0], headers=OWNER)
    assert got["pick"]["engine"] != "voxcpm2"
    assert readers(ready.owner, book, voice=ids[10.0], headers=OWNER)["pick"]["engine"] == "voxcpm2"
    r = ready.owner.post("/api/v2/preflight", headers=OWNER, json={
        "book_id": book, "chapters": [1], "engine": "voxcpm2", "voice": ids[16.0], "kind": "render", "options": {}})
    assert r.status_code == 200, r.text
    assert [(p["code"], p["blocking"]) for p in r.json()["problems"] if p["code"] == "voice_unusable"] == [
        ("voice_unusable", True)]
    assert "too long for this reader (16 s; it takes at most 14 s)" in r.text
