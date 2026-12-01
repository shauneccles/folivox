"""The routes behind "Hear it in the book": where a word is used, the readings to choose from by ear, more like a
pick, and the syllable chips of Fine-tune. espeak-ng's readings come from tests/fixtures/espeak_en.json."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")
from test_ui_v2_jobs import OWNER, studio  # noqa: E402, F401
from test_ui_words import lecture  # noqa: E402

from folivox.qa.phonemes import Unavailable  # noqa: E402
from folivox.ui import inbook_routes  # noqa: E402

WORDS = json.loads((Path(__file__).parent / "fixtures" / "espeak_en.json").read_text("utf-8"))["words"]
FORGE = ("Then, when the fire was lit, Hephaestus went down to the forge. " * 4 +
         "The gods laughed at Hephaestus's limp. ")
RUSSIAN = "Все счастливые семьи похожи друг на друга, каждая несчастливая семья несчастлива по-своему. " * 400


@pytest.fixture
def inbook(studio, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inbook_routes, "RUN", lambda word: WORDS[word])
    return studio


def base(bid, word="Hephaestus"):
    return f"/api/v2/books/{bid}/words/{word}"


def test_the_uses_of_a_word_are_the_askers_own(inbook):
    ann, _ = inbook.guest()
    bob, _ = inbook.guest("Bob")
    bid = inbook.book(ann, text=lecture(FORGE))
    got = ann.get(base(bid) + "/uses")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["total"] == 5 and 1 <= len(body["uses"]) <= 3
    assert body["choose_in"] in [u["id"] for u in body["uses"] if u["word"] in ("Hephaestus", "Hephaestus's")]
    assert {"id", "chapter", "lead", "before", "word", "after"} == set(body["uses"][0])
    assert all(u["word"].startswith("Hephaestus") for u in body["uses"])
    assert bob.get(base(bid) + "/uses").status_code == 404
    assert ann.get(base(bid, "Persephone") + "/uses").json() == {"uses": [], "total": 0, "choose_in": "say"}


def test_choices_are_three_plain_respellings_with_their_sounds(inbook):
    ann, _ = inbook.guest()
    bid = inbook.book(ann, text=lecture(FORGE))
    got = ann.get(base(bid) + "/choices")
    assert got.status_code == 200, got.text
    choices = got.json()["choices"]
    assert len(choices) == 3 and len({c["phonemes"] for c in choices}) == 3
    assert all("'" not in c["say"] and set(c) == {"say", "phonemes", "hint", "loud"} for c in choices)
    assert choices[0]["loud"] in choices[0]["say"].split("-")


def test_the_first_round_never_offers_the_way_saved_now(inbook):
    from folivox.text import candidates, readings

    ann, _ = inbook.guest()
    bid = inbook.book(ann, text=lecture(FORGE))
    first = ann.get(base(bid) + "/choices").json()["choices"]
    saved = first[1]["phonemes"]
    again = ann.get(base(bid) + "/choices", params={"now": saved}).json()["choices"]
    label = candidates.label(readings.from_arpabet(saved))
    assert saved not in {c["phonemes"] for c in again}
    assert label not in {(c["say"], c["loud"]) for c in again} and len(again) == 3
    # sounds a words file takes that aren't a reading (no vowel: "Hmm = /HH M/"): as if nothing were saved
    for odd in ("HH M", "HH XX"):
        got = ann.get(base(bid) + "/choices", params={"now": odd})
        assert got.status_code == 200 and len(got.json()["choices"]) == 3, got.text


def test_no_choice_is_offered_that_could_not_be_saved(inbook, monkeypatch):
    from folivox.text import candidates, readings
    from folivox.ui import words

    ann, _ = inbook.guest()
    bid = inbook.book(ann, text=lecture(FORGE))
    long = readings.from_arpabet(" ".join(["T AE1"] + ["T AH0"] * 25))  # 26 syllables: over 60 letters
    assert len(readings.respell(long)) > words.SAY_LIMIT
    ok = readings.from_arpabet("HH IH0 F IY1 S T AH0 S")
    monkeypatch.setattr(candidates, "first_round", lambda *a, **k: [long, ok])
    monkeypatch.setattr(candidates, "more_like", lambda *a, **k: [long, ok])
    assert [c["say"] for c in ann.get(base(bid) + "/choices").json()["choices"]] == ["hih-fee-stuhs"]
    more = ann.post(base(bid) + "/more", json={"pick": None, "heard": []}).json()["choices"]
    assert [c["say"] for c in more] == ["hih-fee-stuhs"]
    twenty = "T AE1" + " T AH0" * 19  # short enough as sounds, too long as a respelling
    assert len(twenty) <= words.SOUNDS_LIMIT
    built = ann.post(base(bid) + "/build", json={"phonemes": twenty, "stress": 0})
    assert built.status_code == 400 and built.json()["error"] == inbook_routes.TOO_LONG


def test_more_like_a_pick_never_repeats_what_was_heard(inbook):
    ann, _ = inbook.guest()
    bid = inbook.book(ann, text=lecture(FORGE))
    first = [c["phonemes"] for c in ann.get(base(bid) + "/choices").json()["choices"]]
    got = ann.post(base(bid) + "/more", json={"pick": first[0], "heard": first})
    assert got.status_code == 200, got.text
    more = [c["phonemes"] for c in got.json()["choices"]]
    assert len(more) == 3 and not set(more) & set(first)
    around_written = ann.post(base(bid) + "/more", json={"pick": None, "heard": first}).json()["choices"]
    assert around_written and not {c["phonemes"] for c in around_written} & set(first)
    assert ann.post(base(bid) + "/more", json={"pick": "HH XX", "heard": []}).status_code == 400
    assert ann.post(base(bid) + "/more", json={"pick": first[0], "heard": "all"}).status_code == 400


def test_fine_tune_chips_move_the_stress(inbook):
    ann, _ = inbook.guest()
    bid = inbook.book(ann, text=lecture(FORGE))
    chips = ann.post(base(bid) + "/chips", json={"phonemes": "HH IH0 F IY1 S T AH0 S"}).json()
    assert chips["stress"] == 1 and [s["text"] for s in chips["syllables"]] == ["hih", "fee", "stuhs"]
    built = ann.post(base(bid) + "/build", json={"phonemes": "HH IH0 F IY1 S T AH0 S", "stress": 0,
                                                 "vowels": {"2": "IH"}, "consonants": {}})
    assert built.status_code == 200, built.text
    assert built.json()["phonemes"] == "HH IH1 F IY0 S T IH0 S" and built.json()["say"] == "hih-fee-stis"
    bad = ann.post(base(bid) + "/build", json={"phonemes": "HH IH0 F IY1 S T AH0 S", "stress": 9})
    assert bad.status_code == 400


def test_a_reading_too_long_to_save_is_refused_before_anything_is_said(inbook):
    ann, _ = inbook.guest()
    bid = inbook.book(ann, text=lecture(FORGE))
    huge = " ".join(["T AE1"] * 300)
    assert ann.post(base(bid) + "/more", json={"pick": huge, "heard": []}).status_code == 400
    assert ann.post(base(bid) + "/more", json={"pick": None, "heard": [huge]}).status_code == 400
    assert ann.post(base(bid) + "/chips", json={"phonemes": huge}).status_code == 400
    assert ann.post(base(bid) + "/build", json={"phonemes": huge, "stress": 0}).status_code == 400


def test_a_word_too_long_to_pick_by_ear_is_refused_before_any_choice(inbook, monkeypatch):
    monkeypatch.setattr(inbook_routes, "RUN", lambda word: " ".join(["t", "ˈæ"] * 40))
    ann, _ = inbook.guest()
    bid = inbook.book(ann, text=lecture(FORGE))
    got = ann.get(base(bid, "Tatatatatatatatatatatatatatatatatatatatatatatatatatatatatata") + "/choices")
    assert got.status_code == 409 and got.json()["error"] == inbook_routes.TOO_LONG


def test_choosing_by_ear_is_for_one_english_word(inbook):
    ann, _ = inbook.guest()
    ru = inbook.book(ann, text=RUSSIAN)
    got = ann.get(base(ru) + "/choices")
    assert got.status_code == 409 and got.json()["error"] == inbook_routes.ENGLISH_ONLY
    bid = inbook.book(ann, text=lecture(FORGE))
    got = ann.get(base(bid, "Mount Ida") + "/choices")
    assert got.status_code == 409 and got.json()["error"] == inbook_routes.ONE_WORD


def test_without_espeak_ng_the_choices_say_what_is_missing(inbook, monkeypatch):
    def gone(word):
        raise Unavailable("espeak-ng is not installed")
    monkeypatch.setattr(inbook_routes, "RUN", gone)
    ann, _ = inbook.guest()
    bid = inbook.book(ann, text=lecture(FORGE))
    got = ann.get(base(bid) + "/choices")
    assert got.status_code == 503 and got.json()["error"] == inbook_routes.NOT_SET_UP  # a guest isn't told a program
    assert "espeak" not in inbook_routes.NOT_SET_UP
    assert ann.get(base(bid) + "/uses").status_code == 200  # the sentences still play
    own = inbook.book(inbook.owner, OWNER)
    got = inbook.owner.get(base(own) + "/choices", headers=OWNER)
    assert got.status_code == 503 and got.json()["error"] == inbook_routes.NO_ESPEAK  # the owner, who can install it
