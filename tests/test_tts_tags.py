"""Each reader's own tag list (Wave 2, owner decision Q5): what Add a tag offers is what the reader acts on."""
from __future__ import annotations

import pytest

from folivox.tts import tags

ENGINES = ("fish-s2", "fish", "fish-drama3", "cosyvoice3", "openai", "kokoro")


@pytest.mark.parametrize("engine", ENGINES)
def test_vocabulary_tags_are_never_dropped(engine):
    v = tags.vocabulary(engine)
    listed = [t for g in v["groups"] for t in g["tags"]]
    assert all(tags.render(engine, t) for t in listed), [t for t in listed if not tags.render(engine, t)]
    assert {g["name"] for g in v["groups"]} <= {"said", "sounds"}


def test_each_reader_lists_its_own_tags():
    fish = tags.vocabulary("fish-s2")
    assert fish == tags.vocabulary("fish")  # Fish online uses the S2 column
    assert fish["free"] is True
    assert fish["groups"] == [{"name": "said", "tags": ["whisper", "excited", "shouting", "sad"]},
                              {"name": "sounds", "tags": ["sigh", "laughing", "chuckle"]}]
    assert tags.vocabulary("cosyvoice3") == {"groups": [{"name": "sounds", "tags": ["laugh", "sigh", "breath",
                                                                                  "stress"]}], "free": False}
    assert tags.vocabulary("fish-drama3") == fish  # Drama 3 takes free words too (owner decision 2026-12-04)
    assert tags.vocabulary("openai") == {"groups": [], "free": False}


def test_a_reader_takes_a_tag_it_acts_on_and_free_words_only_on_fish():
    assert tags.takes("cosyvoice3", "deep breath") and not tags.takes("cosyvoice3", "speaking slowly, half asleep")
    assert tags.takes("fish-s2", "speaking slowly, half asleep") and tags.takes("fish", "anything at all")
    assert tags.takes("fish-drama3", "speaking slowly, half asleep")
    assert not tags.takes("openai", "whisper")
