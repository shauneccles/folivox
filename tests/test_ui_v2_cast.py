"""The cast in /api/v2 (Characters phase 2): who speaks in a book, their voices, Everyone else, and the run that finds
them, paid from a guest's allowance."""
from __future__ import annotations

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from test_ui_v2_jobs import EN_VOICE, OTHER_VOICE, OWNER, studio, until  # noqa: E402, F401

from folivox import markup as mk  # noqa: E402
from folivox import markup_llm as ml  # noqa: E402
from folivox import voices as catalog  # noqa: E402
from folivox.tts import saved  # noqa: E402
from folivox.ui import book_settings, capabilities  # noqa: E402
from folivox.ui.v2 import cast as v2_cast  # noqa: E402

TALE = ("Chapter 1\n\n\"Come here,\" said Anna.\n\n\"Not yet,\" said Anna.\n\n\"Now,\" said Anna.\n\n"
        "\"Fine,\" said Bob.\n")


def cast_tale(s, c, headers=None, anna=EN_VOICE, bob=""):
    """A book whose markup gives Anna three lines and Bob one, with a character list as a run leaves it."""
    bid = s.book(c, headers, TALE)
    book = s.ui.book(bid)["book"]
    m = mk.Markup(depth=2)
    for sid, name, voice in ((1, "Anna", anna), (2, "Bob", bob)):
        m.ensure_speaker(sid, name)
        m.speaker(sid).voice = voice
    for b in range(3):
        m.assign(0, b, 0, 4, 1)
    m.assign(0, 3, 0, 4, 2)
    mk.stamp(m, book.chapters(2))
    data = s.ui.data_dir
    (data / "markup").mkdir(parents=True, exist_ok=True)
    m.save(data / "markup" / f"{bid}.json")
    bible = ml.Bible(characters=[ml.Character("Anna", gender="f", id=1, lines=3, votes={"gender": {"f": 3}}),
                                 ml.Character("Bob", gender="m", id=2, lines=1)])
    (data / "characters").mkdir(parents=True, exist_ok=True)
    bible.save(data / "characters" / f"{bid}.json")
    return bid


def owners_voice(s, tmp_path, monkeypatch, name="Narrator"):
    import numpy as np
    import soundfile as sf

    monkeypatch.setattr("folivox.voices.user_voices_dir", lambda: tmp_path / "voices")
    wav = tmp_path / "v.wav"
    sf.write(str(wav), (0.3 * np.sin(np.arange(24000 * 5) / 9)).astype("float32"), 24000)
    v = catalog.add("narrator", wav, "Once there was a fox.", name=name, gender="f", lang="en")
    s.ui.owners.set("voice", v.id, "owner", origin="recorded")
    return v


CAST_ROUTES = [("GET", "/cast", None), ("PATCH", "/cast/1", {"voice": EN_VOICE}),
               ("PATCH", "/cast/everyone-else", {"voice": EN_VOICE})]


@pytest.mark.parametrize(("method", "suffix", "body"), CAST_ROUTES)
def test_route_matrix_cast(studio, method, suffix, body):  # noqa: F811
    ann, _ = studio.guest()
    bob, _ = studio.guest("Bob")
    bid = cast_tale(studio, ann)
    r = bob.request(method, f"/api/v2/books/{bid}{suffix}", json=body)
    assert r.status_code == 404 and r.json() == {"error": "Not found"}, r.text
    assert ann.request(method, f"/api/v2/books/{bid}{suffix}", json=body).status_code == 200


def test_the_owner_reads_a_guests_cast_but_does_not_change_it(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    assert studio.owner.get(f"/api/v2/books/{bid}/cast", headers=OWNER).status_code == 200
    for suffix in ("/cast/1", "/cast/everyone-else"):
        r = studio.owner.patch(f"/api/v2/books/{bid}{suffix}", json={"voice": EN_VOICE}, headers=OWNER)
        assert r.status_code == 403 and r.json()["error"] == v2_cast.ONLY_BOOK_OWNER, r.text


def test_the_cast_lists_each_character_with_lines_and_voice(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    got = ann.get(f"/api/v2/books/{bid}/cast").json()
    assert got["everyone_else"] == {"voice": "", "voice_name": "", "narrator": True}
    rows = [(c["id"], c["name"], c["lines"], c["minor"], c["voice"], c["gender"]) for c in got["characters"]]
    assert rows == [(1, "Anna", 3, False, EN_VOICE, "f"), (2, "Bob", 1, True, "", "m")]
    assert got["characters"][0]["voice_name"] == catalog.find(EN_VOICE).name
    assert (got["stale"], got["doubts"], got["first_run"]) == (0, 0, False)
    assert got["run"]["state"] == "idle"


def test_a_book_never_marked_has_an_empty_cast_and_its_first_run_ahead(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = studio.book(ann, text=TALE)
    got = ann.get(f"/api/v2/books/{bid}/cast").json()
    assert (got["characters"], got["first_run"]) == ([], True)


def test_a_correction_outvotes_the_windows_after_it(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    r = ann.patch(f"/api/v2/books/{bid}/cast/1", json={"gender": "m", "age": "old", "name": "Anna Petrovna"})
    assert r.status_code == 200, r.text
    bible = ml.Bible.load(studio.ui.data_dir / "characters" / f"{bid}.json")
    anna = next(c for c in bible.characters if c.id == 1)
    for _ in range(5):  # the windows a later run reads still say "f"
        anna.vote("gender", "f")
    assert (anna.gender, anna.age, anna.name) == ("m", "old", "Anna Petrovna")
    m = mk.Markup.load(studio.ui.data_dir / "markup" / f"{bid}.json")
    assert m.speaker(1).name == "Anna Petrovna"
    assert ann.patch(f"/api/v2/books/{bid}/cast/1", json={"gender": "x"}).status_code == 400
    assert ann.patch(f"/api/v2/books/{bid}/cast/9", json={"gender": "f"}).status_code == 404


def test_a_voice_the_person_cant_use_is_refused_and_one_the_reader_cant_is_saved_with_its_warning(
        studio, tmp_path, monkeypatch):  # noqa: F811
    v = owners_voice(studio, tmp_path, monkeypatch)  # the owner's, not shared
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    for voice in (v.id, "no-such-voice", "fish-clone:mine", "fish-design:a warm old man"):
        r = ann.patch(f"/api/v2/books/{bid}/cast/2", json={"voice": voice})
        assert r.status_code == 400 and r.json()["error"] == v2_cast.VOICE_NOT_YOURS, (voice, r.text)
    built_in = next(x.id for x in catalog.bundled() if x.lang == "en")
    r = ann.patch(f"/api/v2/books/{bid}/cast/2?engine=fish-s2", json={"voice": built_in})
    assert r.status_code == 200, r.text
    assert r.json()["warning"].startswith("Bob: ")  # built-in voices aren't for Fish readers: Everyone else reads
    assert mk.Markup.load(studio.ui.data_dir / "markup" / f"{bid}.json").speaker(2).voice == built_in
    assert ann.patch(f"/api/v2/books/{bid}/cast/2?engine=cosyvoice3", json={"voice": ""}).json()["warning"] is None


def test_everyone_else_is_the_narrator_until_a_voice_is_chosen(studio):  # noqa: F811
    ann, _ = studio.guest()
    bid = cast_tale(studio, ann)
    r = ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": OTHER_VOICE})
    assert r.status_code == 200, r.text
    assert book_settings.load(studio.ui.data_dir, bid).everyone_else == OTHER_VOICE
    got = ann.get(f"/api/v2/books/{bid}/cast").json()["everyone_else"]
    assert got == {"voice": OTHER_VOICE, "voice_name": catalog.find(OTHER_VOICE).name, "narrator": False}
    assert ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": "nope"}).status_code == 400
    assert ann.patch(f"/api/v2/books/{bid}/cast/everyone-else", json={"voice": ""}).status_code == 200
    assert book_settings.load(studio.ui.data_dir, bid).everyone_else == ""


KEPT_ROUTES = [("PATCH", "")]


def test_only_the_owner_shares_a_kept_voice(studio):  # noqa: F811
    saved.add("fish", "fv-1", "Old sailor", "clone")
    ann, _ = studio.guest()
    for vid in ("fv-1", "nope"):
        r = ann.patch(f"/api/v2/kept-voices/fish/{vid}", json={"shared": True})
        assert r.status_code == 403, r.text
    assert not capabilities.saved_voice_shared("fish", "fv-1", studio.ui.owners)


def test_the_owner_shares_a_kept_voice_and_only_then_a_guest_sees_it(studio):  # noqa: F811
    saved.add("fish", "fv-1", "Old sailor", "clone")
    saved.add("fish", "fv-2", "Young clerk", "clone")
    ann, _ = studio.guest()
    assert ann.get("/api/v2/kept-voices?engine=fish").json()["voices"] == []
    r = ann.patch("/api/v2/kept-voices/fish/fv-1", json={"shared": True})
    assert r.status_code == 403, r.text
    r = studio.owner.patch("/api/v2/kept-voices/fish/fv-1", json={"shared": True}, headers=OWNER)
    assert r.status_code == 200, r.text
    assert capabilities.saved_voice_shared("fish", "fv-1", studio.ui.owners)
    listed = ann.get("/api/v2/kept-voices?engine=fish").json()["voices"]
    assert [(x["id"], x["name"]) for x in listed] == [("fv-1", "Old sailor")]
    owner = studio.owner.get("/api/v2/kept-voices?engine=fish", headers=OWNER).json()["voices"]
    assert {(x["id"], x["shared"]) for x in owner} == {("fv-1", True), ("fv-2", False)}
    assert studio.owner.patch("/api/v2/kept-voices/fish/nope", json={"shared": True},
                              headers=OWNER).status_code == 404
    bid = cast_tale(studio, ann)
    assert ann.patch(f"/api/v2/books/{bid}/cast/2", json={"voice": "fish:fv-1"}).status_code == 200
    assert ann.patch(f"/api/v2/books/{bid}/cast/2", json={"voice": "fish:fv-2"}).status_code == 400
