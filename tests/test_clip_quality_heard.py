"""What a reader typed against what Whisper heard in their clip (folivox.voices.heard)."""
from folivox.voices.heard import Diff, compare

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
    typed = "我冒了严寒，回到相隔二千余里，别了二十余年的故乡去。"
    assert compare(typed, typed, "zh").light == "green"
    h = compare(typed, typed.replace("严寒", "严汉"), "zh")  # one character in 26: Whisper may write a homophone
    assert h.diffs == [Diff("寒", "汉", True)] and h.light == "amber"
    assert compare(typed, typed.replace("别了二十余年的", ""), "zh").light == "red"


def test_round_trip_to_json():
    h = compare(TYPED, TYPED.replace("slowly", "suddenly"), "en")
    d = h.to_json()
    assert d["light"] == "red" and d["diffs"] == [{"typed": "slowly", "heard": "suddenly", "major": True}]
    assert d["heard"] == TYPED.replace("slowly", "suddenly")
