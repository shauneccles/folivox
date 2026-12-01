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


def test_spelling_reading_says_classical_names_the_english_way():
    cases = {"Tiresias": "T AY0 R EH1 S IY0 AH0 S",  # first syllable long after a consonant, i before a vowel "ee"
             "Thucydides": "TH UW0 S IH1 D IH0 D IY0 Z",  # stressed open antepenult short, final -es "eez"
             "Persephone": "P ER0 S EH1 F AH0 N IY0",  # er before a consonant, final e said
             "Xerxes": "Z ER1 K S IY0 Z",  # initial x "z", -es after a consonant in two syllables too
             "Hephaestus": "HH IH0 F IY1 S T AH0 S",  # ae "ee", a heavy penult takes the stress
             "Aeschylus": "IY1 S K IH0 L AH0 S"}
    for word, arpabet in cases.items():
        assert R.to_arpabet(R.spelling_reading(word)) == arpabet, word


def test_spelling_reading_with_the_stress_or_a_letter_read_otherwise():
    # a stressed i before a vowel is long; the syllable that lost the stress is reduced
    assert R.to_arpabet(R.spelling_reading("Iphigenia", stress=3)) == "IH0 F IH0 JH IH0 N AY1 AH0"
    # ch read as h, and a final unstressed -ain reduced
    assert R.to_arpabet(R.spelling_reading("Cuchulain", letters={"ch": "HH"})) == "K AH1 HH AH0 L IH0 N"
    # the stress moved onto a light last-but-one syllable: its vowel short (koo-HULL-in), the first one long again
    assert R.to_arpabet(R.spelling_reading("Cuchulain", stress=1, letters={"ch": "HH"})) == "K UW0 HH AH1 L IH0 N"
    assert R.spelling_alternatives("Cuchulain") == [{"ch": "HH"}, {"ch": "CH"}]
    assert {"sch": "SH"} in R.spelling_alternatives("Aeschylus")
    assert R.spelling_alternatives("Ganymede") == []


def test_chips_build_and_hold_no_ipa():
    r = R.from_arpabet("HH IH0 F IY1 S T AH0 S")
    chips = R.chips(r, run=run)
    text = json.dumps(chips, ensure_ascii=False)
    assert not re.search(r"[ɑæʌəɚɛɪɔʊɜθðʃʒŋɹˈˌː]", text)
    assert [c["text"] for c in chips["syllables"]] == ["hih", "fee", "stuhs"] and chips["stress"] == 1
    louder = R.build(r, stress=0, vowels={2: "IH"})
    assert R.to_arpabet(louder) == "HH IH1 F IY0 S T IH0 S"


def test_a_consonant_chip_names_its_place_as_build_takes_it():
    r = R.from_arpabet("T EH1 L IH0 M AE0 CH AH0 S")
    (ch, s) = R.chips(r)["syllables"][3]["consonants"]
    assert (ch["at"], s["at"]) == ("3:onset0", "3:coda0")
    assert R.to_arpabet(R.build(r, consonants={ch["at"]: "K"})) == "T EH1 L IH0 M AE0 K AH0 S"


def test_hint_rhymes_the_loud_syllable():
    assert "see" in R.hint(R.from_arpabet("HH IH0 F IY1 S T AH0 S"), run=run)
    assert R.hint(R.from_arpabet("ZH OY1 R K"), run=run) == ""


def test_hints_come_back_once_espeak_ng_is_there():
    from folivox.qa.phonemes import Unavailable

    up = {"now": False}

    def studio(word):  # one studio: espeak-ng is installed between two calls
        if not up["now"]:
            raise Unavailable("espeak-ng is not installed")
        return WORDS[word]
    R._rhymes.cache_clear()
    heph = R.from_arpabet("HH IH0 F IY1 S T AH0 S")
    assert R.hint(heph, run=studio) == ""
    up["now"] = True
    assert "see" in R.hint(heph, run=studio)


def test_letters_outside_english_are_folded_not_dropped():
    assert len(R.spelling_reading("Zoë").syls) == 2
    assert R.to_arpabet(R.spelling_reading("Ægir")).split()[0] == "IY1"  # æ read as ae, not dropped
    assert R.to_arpabet(R.spelling_reading("Ōðinn")).split()[:2] == ["OW1", "TH"]


def test_the_loud_part_is_named_by_its_syllable():
    assert R.loud(R.from_arpabet("HH IH0 F IY1 S T AH0 S")) == "fee"
    assert R.loud(R.from_arpabet("Y UH0 R IH1 D IH0 S IY0")) != R.loud(R.from_arpabet("Y UH0 R IH0 D IH1 S IY0"))


def test_bad_arpabet_is_refused():
    with pytest.raises(ValueError):
        R.from_arpabet("HH XX")
    with pytest.raises(ValueError):
        R.from_arpabet("")
