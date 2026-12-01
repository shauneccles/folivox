"""Readings of a word: espeak-ng's (recorded in tests/fixtures/espeak_en.json), the spelling's, ARPAbet both ways, the
plain respelling a person sees, rhyme hints and syllable chips."""
import json
import re
from pathlib import Path

import pytest

from folivox.text import readings as R

WORDS = json.loads((Path(__file__).parent / "fixtures" / "espeak_en.json").read_text("utf-8"))["words"]


def run(word: str) -> str:
    return WORDS[word]


def test_espeak_reading_to_arpabet_and_back():
    r = R.espeak_reading("Persephone", run=run)
    assert R.to_arpabet(r) == "P ER0 S EH1 F AH0 N IY0"
    assert R.from_arpabet(R.to_arpabet(r)).key() == r.key()


def test_respelling_is_plain():
    hephaestus = R.from_arpabet("HH IH0 F IY1 S T AH0 S")
    assert R.respell(hephaestus) == "hih-fee-stuhs"
    for word in ("Persephone", "Clytemnestra", "Iphigenia", "Ganymede", "Leicester"):
        assert "'" not in R.respell(R.espeak_reading(word, run=run))


def test_spelling_reading_follows_classical_rules():
    persephone = R.to_arpabet(R.spelling_reading("Persephone")).split()
    assert persephone[-1] == "IY0" and "F" in persephone
    assert R.spelling_reading("Clytemnestra").stress == 2
    assert R.to_arpabet(R.spelling_reading("Thucydides")).endswith("D IY0 Z")


def test_chips_build_and_hold_no_ipa():
    r = R.from_arpabet("HH IH0 F IY1 S T AH0 S")
    chips = R.chips(r, run=run)
    text = json.dumps(chips, ensure_ascii=False)
    assert not re.search(r"[ɑæʌəɚɛɪɔʊɜθðʃʒŋɹˈˌː]", text)
    assert [c["text"] for c in chips["syllables"]] == ["hih", "fee", "stuhs"] and chips["stress"] == 1
    louder = R.build(r, stress=0, vowels={2: "IH"})
    assert R.to_arpabet(louder) == "HH IH1 F IY0 S T IH0 S"


def test_hint_rhymes_the_loud_syllable():
    assert "see" in R.hint(R.from_arpabet("HH IH0 F IY1 S T AH0 S"), run=run)
    assert R.hint(R.from_arpabet("ZH OY1 R K"), run=run) == ""


def test_bad_arpabet_is_refused():
    with pytest.raises(ValueError):
        R.from_arpabet("HH XX")
    with pytest.raises(ValueError):
        R.from_arpabet("")
