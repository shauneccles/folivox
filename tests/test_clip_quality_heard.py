"""What a reader typed against what Whisper heard in their clip (folivox.voices.heard)."""
from folivox.voices.heard import Diff, compare, merge

TYPED = "In the morning a light mist rose above the river. The old bridge slowly appeared out of the white haze."


def test_the_same_words_are_green():
    h = compare("At twelve, the old bridge slowly appeared!", "at 12 the Old bridge slowly appeared.", "en")
    assert h.diffs == [] and h.light == "green"


def test_a_swapped_word_is_red():
    h = compare(TYPED, TYPED.replace("slowly", "suddenly"), "en")
    assert h.diffs == [Diff("slowly", "suddenly", True)] and h.light == "red"


def test_a_dropped_function_word_is_amber():
    h = compare(TYPED, TYPED.replace("out of the white", "out of white"), "en")
    assert h.diffs == [Diff("the", "", False)] and h.light == "amber"


def test_a_word_that_sounds_alike_is_amber():
    h = compare(TYPED, TYPED.replace("haze", "hays"), "en")
    assert [d.major for d in h.diffs] == [False] and h.light == "amber"


def test_a_missing_sentence_is_one_major_diff():
    h = compare(TYPED, "In the morning a light mist rose above the river.", "en")
    assert len(h.diffs) == 1 and h.diffs[0].heard == "" and h.diffs[0].major and h.light == "red"
    assert h.diffs[0].typed.startswith("the old bridge")


def test_chinese_is_compared_by_character():
    # a clip's length of text (a 10-16 s clip says 50-80 characters): Lu Xun, 故乡 (1921)
    typed = "我冒了严寒，回到相隔二千余里，别了二十余年的故乡去。时候既然是深冬；渐近故乡时，天气又阴晦了，冷风吹进船舱中，呜呜的响。"
    assert compare(typed, typed, "zh").light == "green"
    h = compare(typed, typed.replace("严寒", "严汉"), "zh")  # one character in 50: Whisper may write a homophone
    assert h.diffs == [Diff("寒", "汉", True)] and h.light == "amber"
    assert compare(typed, typed.replace("别了二十余年的", ""), "zh").light == "red"


def test_round_trip_to_json():
    h = compare(TYPED, TYPED.replace("slowly", "suddenly"), "en")
    d = h.to_json()
    assert d["light"] == "red" and d["diffs"] == [{"typed": "slowly", "heard": "suddenly", "major": True}]
    assert d["heard"] == TYPED.replace("slowly", "suddenly")


GATE = "The old key was hidden under the stone by the gate."
HEARD = "The old quay was hidden under a stone by the old gate."


def test_merge_takes_only_the_chosen_differences():
    diffs = compare(GATE, HEARD, "en").diffs
    assert diffs == [Diff("key", "quay", True), Diff("the", "a", False), Diff("", "old", True)]
    assert merge(GATE, HEARD, "en", [0]) == "The old quay was hidden under the stone by the gate."
    assert merge(GATE, HEARD, "en", [0, 2]) == "The old quay was hidden under the stone by the old gate."
    assert merge(GATE, HEARD, "en", []) == GATE
    assert merge(GATE, HEARD, "en", [0, 1, 2]) == "The old quay was hidden under a stone by the old gate."


def test_merge_keeps_punctuation_and_numbers_as_typed():
    typed, heard = "At 12, the key turned. It was late!", "at twelve the quay turned it was late"
    assert merge(typed, heard, "en", [0]) == "At 12, the quay turned. It was late!"
    assert merge("Then the end. Nothing more.", "then the nothing more", "en", [0]) == "Then the. Nothing more."


def test_a_word_left_out_and_a_word_added():
    assert merge("We sailed home today.", "we sailed home", "en", [0]) == "We sailed home."
    assert merge("We sailed home.", "we sailed slowly home", "en", [0]) == "We sailed slowly home."


def test_chinese_is_not_merged_word_by_word():
    typed = "我冒了严寒，回到相隔二千余里，别了二十余年的故乡去。"
    assert merge(typed, typed.replace("严寒", "严汉"), "zh", [0]) is None
    assert compare(typed, typed.replace("严寒", "严汉"), "zh").mergeable is False
    assert compare(GATE, HEARD, "en").mergeable is True
