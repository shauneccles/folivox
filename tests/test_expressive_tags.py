"""Expressive tags: QA, tag text limits, bracketed book text, inline tags, the per-engine tag table.

Inputs are the observed outputs of the 2026-12-01 spike (docs/superpowers/specs/2026-12-01-expressive-tags-design.md),
public-domain text from Alice's Adventures in Wonderland.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

ALICE = "Alice was beginning to get very tired of sitting by her sister on the bank, and of having nothing to do."
# what Whisper heard from CosyVoice 3 given "[whisper] " + ALICE (spike run cv, seed 11)
HEARD_PLAIN = "Alice was beginning to get very tired of sitting by her sister on the bank and of having nothing to do."
HEARD_WHISPER = "Whisper, " + HEARD_PLAIN


class _Synth:
    def __init__(self, audio, sample_rate):
        self.audio, self.sample_rate, self.seconds = audio, sample_rate, 0.0


class _Engine:
    sample_rate = 1000
    local = True


class _Says:
    """Stub engine: every take is heard as ``heard`` (tone of a natural length for it)."""

    engine = _Engine()

    def __init__(self, heard: str):
        self.heard, self.calls = heard, []

    def synthesize(self, key, text, seed, speed=1.0):
        self.calls.append(text)
        n = int(len(self.heard) * 0.065 * 1000)
        return _Synth((0.5 * np.sin(np.arange(n) / 3)).astype(np.float32), 1000)


class _Hears:
    def __init__(self, synth):
        self.synth = synth

    def transcribe(self, audio, sr):
        return self.synth.heard


def _take(heard: str, text: str):
    from folivox.pipeline import RenderOptions, _best_take
    from folivox.qa import threshold_for

    synth = _Says(heard)
    opts = RenderOptions(output=Path("x.m4b"), voice_wav=Path("v.wav"), max_takes=2, lang="en")
    sc, _audio, _hyp, attempts = _best_take(synth, _Hears(synth), opts, "k", text, ALICE)
    return sc, threshold_for(ALICE, opts.qa_threshold, "en"), attempts


def test_a_take_that_reads_its_tag_aloud_fails_qa():
    sc, limit, attempts = _take(HEARD_WHISPER, "[whisper] " + ALICE)
    assert sc > limit
    assert len(attempts) == 2  # retaken, as any failed take is


def test_the_same_take_passes_when_its_tag_is_not_heard():
    sc, limit, _ = _take(HEARD_PLAIN, "[whisper] " + ALICE)
    assert sc <= limit


def test_a_word_of_the_book_that_looks_like_the_tag_is_not_a_tag_read_aloud():
    from folivox.qa import tags_read_aloud

    text = "[whisper] She heard a whisper in the hall."
    assert tags_read_aloud(text, "She heard a whisper in the hall.", "She heard a whisper in the hall.", "en") == []


def test_a_multi_word_tag_cut_by_the_server_is_caught():
    from folivox.qa import tags_read_aloud

    # Fish S2, spike case g-default: the server cut "[whisper in small voice]" and read part of it
    text = "and she hoped they would remember [whisper in small voice] her saucer of milk at tea time"
    source = "and she hoped they would remember her saucer of milk at tea time"
    heard = "and she hoped they would remember Small Voice, her saucer of milk at tea time"
    assert tags_read_aloud(text, source, heard, "en") == ["small", "voice"]


def test_phoneme_markup_of_a_pronunciation_is_not_a_tag():
    from folivox.qa import tags_read_aloud

    assert tags_read_aloud("Say [T AH0] now.", "Say now.", "Say tah now.", "en") == []


# ---- tag text --------------------------------------------------------------------------------------------------

SAD = "[speaking slowly and sadly, almost in tears]"  # an S2 free-form tag from the spike: 44 characters


def test_a_long_free_form_tag_imports_from_the_text_form():
    from folivox import markup as mk

    spans, marks = mk.parse_block(f"{SAD} {ALICE}", ALICE)
    assert spans == [mk.Span(-1, 0, len(ALICE), 0, ("speaking slowly and sadly, almost in tears",))]
    assert marks == []


def test_a_tag_longer_than_eighty_characters_is_still_refused():
    from folivox import markup as mk

    with pytest.raises(mk.MarkupError):
        mk.parse_block(f"[{'x' * 81}] {ALICE}", ALICE)


# ---- bracketed book text ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["en", "ru", "de", "pl"])
def test_bracketed_notes_are_dropped_and_other_bracketed_text_is_read(lang):
    from folivox.lang import get

    out = get(lang).normalize("[Illustration: The White Rabbit checks his watch] Alice opened the little door. "
                              "He paused [sic] and went on. [Figure 3] [Plate II] [footnote 2: see above] [1]")
    assert "[" not in out and "]" not in out
    assert "Illustration" not in out and "Rabbit" not in out and "Figure" not in out and "Plate" not in out
    assert "footnote" not in out.lower() and "see above" not in out
    assert "He paused sic and went on." in out
    assert out.startswith("Alice opened the little door.")


def test_a_fish_fragment_no_longer_carries_book_brackets_as_a_direction():
    from folivox.book import Block, BlockKind, Chapter
    from folivox.text.chunk import ChunkOptions, plan_chapter

    door = "Alice opened the little door and looked along the passage."
    ch = Chapter("", [Block(BlockKind.PARAGRAPH, "[Illustration] " + door)])
    chunks = plan_chapter(ch, ChunkOptions(lang="en", local_engine=False, speak_headings=False))
    assert [c.text for c in chunks] == [door]


# ---- inline tags -------------------------------------------------------------------------------------------------

DOOR = "Alice opened the door, and there, to her great surprise, stood the White Rabbit with a pair of gloves."


def _plan(text: str, marks: list[tuple[str, str]], tags: bool = True, ctx=None):
    from folivox.book import Block, BlockKind, Chapter
    from folivox.markup import Markup
    from folivox.text.chunk import ChunkOptions, MarkupContext, plan_chapter

    mk = Markup()
    for word, tag in marks:
        mk.add_mark(0, 0, text.index(word), tag)
    ch = Chapter("", [Block(BlockKind.PARAGRAPH, text)])
    return plan_chapter(ch, ChunkOptions(lang="en", local_engine=False, speak_headings=False),
                        ctx(mk) if ctx else MarkupContext(mk, 0, tags))


def test_an_inline_tag_stays_inside_its_sentence():
    # before: two requests, "…surprise," and "[emphasis] stood the White Rabbit…", with 0.25 s between them
    chunks = _plan(DOOR, [("stood", "emphasis")])
    assert [c.text for c in chunks] == [DOOR.replace("stood", "[emphasis] stood")]
    assert chunks[0].source == DOOR
    assert chunks[0].markup == "[emphasis]"


def test_a_tag_the_engine_does_not_take_leaves_the_sentence_whole():
    chunks = _plan(DOOR, [("stood", "emphasis")], tags=False)
    assert [c.text for c in chunks] == [DOOR]
    assert chunks[0].markup == ""


def test_a_tag_before_a_sentence_goes_with_that_sentence_in_one_request():
    text = "Alice sat down on the bank. She sighed and looked at the river."
    chunks = _plan(text, [("She", "sighs")])
    assert [c.text for c in chunks] == ["Alice sat down on the bank. [sighs] She sighed and looked at the river."]
    assert chunks[0].source == text


def test_a_tag_at_the_start_of_a_paragraph_is_kept():
    chunks = _plan(DOOR, [("Alice", "whisper")])
    assert [c.text for c in chunks] == ["[whisper] " + DOOR]
    assert chunks[0].source == DOOR


def test_two_inline_tags_in_one_fragment():
    chunks = _plan(DOOR, [("and there", "short pause"), ("stood", "emphasis")])
    assert [c.text for c in chunks] == ["Alice opened the door, [short pause] and there, to her great surprise, "
                                        "[emphasis] stood the White Rabbit with a pair of gloves."]
    assert chunks[0].markup == "[short pause][emphasis]"


class _DropsLastSentence(_Says):
    """Long inputs lose their last sentence; tags are acted on, never heard."""

    def __init__(self):
        super().__init__("")

    def synthesize(self, key, text, seed, speed=1.0):
        import re

        from folivox.text.chunk import sentences

        parts = sentences(text, "en")
        spoken = " ".join(parts[:-1]) if len(text) > 50 and len(parts) > 1 else text
        self.heard = re.sub(r"\[[^\]]*\]\s*", "", spoken)
        return super().synthesize(key, text, seed, speed)


def test_a_split_fragment_checks_each_half_without_its_tags():
    from folivox.pipeline import RenderOptions, _best_take

    synth = _DropsLastSentence()
    opts = RenderOptions(output=Path("x.m4b"), voice_wav=Path("v.wav"), max_takes=2, lang="en")
    text = "Alice sat down on the bank of the river. [sighs] She sighed."
    _sc, _audio, hyp, attempts = _best_take(synth, _Hears(synth), opts, "k", text, "Alice sat down on the bank of "
                                            "the river. She sighed.")
    assert hyp.endswith("She sighed.")
    assert len(attempts) == 4  # two failed whole takes, then each half passes at once (its check text has no tag)


# ---- the per-engine tag table ----------------------------------------------------------------------------------

FREE = "speaking slowly and sadly, almost in tears"


@pytest.mark.parametrize(("engine", "tag", "out"), [
    ("fish-s2", "whisper", "[whisper]"), ("fish-s2", FREE, f"[{FREE}]"), ("fish", "laughing", "[laughing]"),
    ("fish-drama3", "laughing", "[laughing]"), ("fish-drama3", "sigh", "[sigh]"),  # as written, like Fish S2
    ("fish-drama3", "whisper", "[whisper]"), ("fish-drama3", FREE, f"[{FREE}]"),
    ("cosyvoice3", "laughing", "[laughter]"), ("cosyvoice3", "chuckle", "[laughter]"),
    ("cosyvoice3", "sighs", "[sigh]"),
    ("cosyvoice3", "breath", "[breath]"), ("cosyvoice3", "emphasis", "<strong>"), ("cosyvoice3", "whisper", ""),
    ("cosyvoice3", "pause", ""), ("cosyvoice3", FREE, ""),
    ("openai", "laughing", ""), ("elevenlabs", "sigh", ""),
])
def test_each_engine_gets_its_own_spelling_of_a_tag_or_nothing(engine, tag, out):
    from folivox.tts import tags

    assert tags.render(engine, tag) == out


SERPENT = "I'm not a serpent, said Alice indignantly. Let me alone!"


def test_cosyvoice_gets_only_its_own_tokens_and_nothing_it_would_read_aloud():
    from folivox.text.chunk import MarkupContext

    plain = _plan(SERPENT, [])[0].text
    chunks = _plan(SERPENT, [("not", "emphasis"), ("said", "whisper"), ("Let", "laughing")],
                   ctx=lambda mk: MarkupContext(mk, 0, True, "cosyvoice3"))
    want = plain.replace("not", "<strong>not</strong>", 1).replace("Let", "[laughter] Let")
    assert [c.text for c in chunks] == [want]
    assert chunks[0].source == plain
    assert chunks[0].markup == "<strong>[laughter]"


def test_a_render_tells_the_planner_its_engine():
    from folivox.markup import Markup
    from folivox.pipeline import RenderOptions, tag_context

    opts = RenderOptions(output=Path("x.m4b"), tts="cosyvoice3")
    ctx = tag_context(Markup(), 0, opts)
    assert ctx.tags and ctx.engine == "cosyvoice3"  # before: CosyVoice 3 got no tags at all
    assert not tag_context(Markup(), 0, RenderOptions(output=Path("x.m4b"), tts="openai")).tags


def test_fish_fragments_are_never_longer_than_one_server_chunk():
    from folivox.pipeline import RenderOptions, chunk_options
    from folivox.tts import native

    opts = RenderOptions(output=Path("x.m4b"), tts="fish-s2", max_chars=5000)
    assert chunk_options(opts, None, "en").max_chars == native.FISH_TEXT_CHUNK
    cosy = RenderOptions(output=Path("x.m4b"), tts="cosyvoice3", max_chars=5000)
    assert chunk_options(cosy, None, "en").max_chars == 5000


# ---- suggestions ---------------------------------------------------------------------------------------------------

def _chapter(*paras: str):
    from folivox.book import Block, BlockKind, Chapter

    return Chapter("VII", [Block(BlockKind.PARAGRAPH, p) for p in paras])


ANGRY = '"I\'m not a serpent!" said Alice indignantly. "Let me alone!"'
RIDDLES = '"Come, we shall have some fun now!" thought Alice. "I\'m glad they\'ve begun asking riddles."'
SIGHED = 'Alice sighed wearily. "I think you might do something better with the time," she said.'
BUTTER = '"It was the BEST butter," the March Hare meekly replied.'
SHOUTED = '"Off with her head!" the Queen shouted angrily.'


def test_rules_suggest_a_tag_where_the_text_says_how_a_line_is_spoken():
    from folivox import tag_suggest as ts

    found = ts.by_rules([_chapter(ANGRY, RIDDLES, SIGHED, BUTTER, SHOUTED)], "en")
    assert [(s.block, s.tag) for s in found] == [(0, "angry"), (2, "sigh"), (3, "emphasis"), (4, "shouting")]
    angry, sigh, best, off = found
    assert ANGRY[angry.at:].startswith("I'm not a serpent")  # in front of the line the attribution is about
    assert SIGHED[sigh.at:].startswith("I think")  # the attribution comes first: the next line is the sighed one
    assert BUTTER[best.at:].startswith("BEST")
    assert SHOUTED[off.at:].startswith("Off with her head")
    assert all(s.by == "rules" and s.why for s in found)


def test_rules_leave_other_languages_alone():
    from folivox import tag_suggest as ts

    assert ts.by_rules([_chapter("— Ты куда? — шёпотом спросила соседка.")], "ru") == []


def test_suggestions_are_kept_apart_from_the_marks_and_never_reach_the_audio():
    from folivox import markup as mk
    from folivox import tag_suggest as ts
    from folivox.text.chunk import ChunkOptions, MarkupContext, plan_chapter

    ch = _chapter(ANGRY)
    m = mk.Markup()
    assert ts.add(m, ts.by_rules([ch], "en")) == 1
    assert m.chapters[0].marks == [] and len(m.chapters[0].suggestions) == 1
    back = mk.Markup.from_dict(m.to_dict())
    assert back.chapters[0].suggestions == m.chapters[0].suggestions
    chunks = plan_chapter(ch, ChunkOptions(lang="en", local_engine=False, speak_headings=False),
                          MarkupContext(back, 0, True, "fish-s2"))
    assert all("[" not in c.text for c in chunks)


def test_accepting_a_suggestion_makes_it_a_tag_and_dismissing_one_keeps_it_away():
    from folivox import markup as mk
    from folivox import tag_suggest as ts

    ch = _chapter(ANGRY, SHOUTED)
    m = mk.Markup()
    ts.add(m, ts.by_rules([ch], "en"))
    first, second = m.chapters[0].suggestions
    assert ts.accept(m, 0, first["b"], first["at"], first["tag"])
    assert m.chapters[0].marks == [mk.Mark(0, first["at"], "angry")]
    assert ts.dismiss(m, 0, second["b"], second["at"], second["tag"])
    assert m.chapters[0].suggestions == []
    assert ts.add(m, ts.by_rules([ch], "en")) == 0  # neither the accepted nor the dismissed one comes back
    assert not ts.accept(m, 0, 9, 0, "angry")  # nothing there to accept


class _ModelSays:
    """A language model that answers every window with the same tags."""

    def __init__(self, reply: str):
        self.reply, self.prompts = reply, []

    def complete(self, prompt, system=None, temperature=0.3):
        self.prompts.append(prompt)
        return self.reply

    complete_json = complete


def test_the_model_suggester_places_each_tag_before_the_word_it_names_and_checks_the_tag():
    import json

    from folivox import markup_llm as ml
    from folivox import tag_suggest as ts

    reply = json.dumps({"tags": {"0": {"tag": "whisper", "before": "Let"}, "1": {"tag": "made-up", "before": "Come"},
                                  "3": {"tag": "sad", "before": "nowhere"}}})
    llm = _ModelSays(reply)
    runner = ml.Runner(llm, "fake", ml.Cache(None))
    found = ts.with_model([_chapter(ANGRY, RIDDLES, "No speech here at all.", BUTTER)], "en", runner)
    assert [(s.block, s.tag, ANGRY[s.at:s.at + 3]) for s in found] == [(0, "whisper", "Let")]
    assert found[0].by == "model"
    assert "No speech here" not in llm.prompts[0]  # only paragraphs with speech are sent, as the markup does
